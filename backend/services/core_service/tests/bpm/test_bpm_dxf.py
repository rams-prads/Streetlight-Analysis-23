"""The reader of DXF drawings and what is measured on them (SRS BPM-FR-005): units, blocks, curves, loose lines, odd plots, and files it has to refuse."""
import math

import pytest

from app.api.v1.bpm.site import SITE_SETTINGS
from app.core import dxf
from app.core.dxf import DxfError, Shape, outlines, read, ring_area, write
from app.core.plan_drawing import extra_rules, measure, sample

LAYERS, RULES = SITE_SETTINGS["drawing"]["layers"], SITE_SETTINGS["drawing"]["rules"]


def moved(shapes, f):
    return [Shape(s.layer, [f(x, y) for x, y in s.points], s.closed) for s in shapes]


def taken(shapes, unit="M"):
    return measure(read(write(shapes, unit).encode()), LAYERS)


def without(*layers):
    return [s for s in sample(LAYERS) if s.layer not in layers]


def raw(*pairs, before=""):
    return ("0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n6\n0\nENDSEC\n" + before + "0\nSECTION\n2\nENTITIES\n" + "\n".join(str(p) for p in pairs) + "\n0\nENDSEC\n0\nEOF\n").encode()


def test_the_sample_measures_the_same_in_any_unit_and_however_it_lies():
    first = taken(sample(LAYERS))
    assert (first["plotSqm"], first["groundCoverSqm"], first["builtUpSqm"], first["floors"], first["heightM"]) == (216, 117, 351, 3, 9)
    assert (first["setbackFrontM"], first["setbackRearM"], first["setbackSideM"]) == (3, 2, 1.5) and not first["outside"]
    assert all(r["ok"] for r in extra_rules(RULES, first, "HOUSE", True))
    turn, far = math.radians(37), 2_000_000  # a drawing in map coordinates, turned to the north
    ways = [("MM", lambda x, y: (x * 1000, y * 1000)), ("FT", lambda x, y: (x / 0.3048, y / 0.3048)), ("M", lambda x, y: (-x, y)),
            ("M", lambda x, y: (far + x * math.cos(turn) - y * math.sin(turn), far + x * math.sin(turn) + y * math.cos(turn)))]
    for unit, f in ways:
        got = taken(moved(sample(LAYERS), f), unit)
        for k in ("plotSqm", "groundCoverSqm", "builtUpSqm", "heightM", "setbackFrontM", "setbackRearM", "setbackSideM"):
            assert got[k] == pytest.approx(first[k], abs=0.03), (unit, k)
    # a file that does not name its unit is asked about, and an answer is not used over what a file does say
    with pytest.raises(DxfError, match="unit"):
        read(write(sample(LAYERS), None).encode())
    assert read(write(sample(LAYERS), None).encode(), "M").unit == "M" and read(write(sample(LAYERS), "M").encode(), "MM").unit == "M"


def test_what_cannot_be_read_is_said_plainly():
    for data, words in ((b"AC1032\0\0", "DWG"), (b"AutoCAD Binary DXF\r\n\x1a\x00rest", "binary"), (b"%PDF-1.7", "not a DXF"), (b"", "not a DXF"), (raw(0, "LINE", 8), "Nothing|damaged"), (raw(0, "TEXT", 8, "PLOT"), "Nothing is drawn"),
                        (raw(0, "LINE", 8, "PLOT", 10, "nan", 20, 0, 11, 1, 21, 1), "cannot be read"), (b"0\nSECTION\nx\ny\n", "damaged")):
        with pytest.raises(DxfError, match=words):
            read(data)
    with pytest.raises(DxfError, match="ROAD .*HEIGHT"):
        taken(without("ROAD", "HEIGHT"))
    with pytest.raises(DxfError, match="FLOOR_0"):
        taken(without("FLOOR_0", "FLOOR_1_TO_2"))
    with pytest.raises(DxfError, match="not closed"):
        taken(without("PLOT") + [Shape("PLOT", [(0, 0), (12, 0), (12, 18)], False)])
    with pytest.raises(DxfError, match="2 outlines"):
        taken(sample(LAYERS) + [Shape("PLOT", [(30, 0), (40, 0), (40, 9)], True)])
    with pytest.raises(DxfError, match="Floor 1 is drawn on two"):
        taken(sample(LAYERS) + [Shape("FLOOR_1", [(0, 0), (9, 0), (9, 9)], True)])


def test_blocks_curves_and_loose_lines():
    # four separate lines, one drawn backwards, make a plot; the same outline twice is one
    corners = [(0, 0), (10, 0), (10, 5), (0, 5)]
    lines = [Shape("A", [corners[i], corners[(i + 1) % 4]][:: -1 if i == 2 else 1], False) for i in range(4)]
    assert [round(abs(ring_area(r)), 2) for r in outlines(lines)] == [50]
    assert len(outlines([Shape("A", corners, True), Shape("A", corners, True)])) == 1
    # a half circle by its bulge, a circle, and a block put down twice, turned, doubled, on the layer it is put on
    half = read(raw(0, "LWPOLYLINE", 8, "A", 90, 2, 70, 1, 10, 0, 20, 0, 42, 1, 10, 10, 20, 0, 0, "CIRCLE", 8, "B", 10, 0, 20, 0, 40, 5))
    a, b = (outlines([s for s in half.shapes if s.layer == k])[0] for k in "AB")
    assert abs(ring_area(a)) == pytest.approx(math.pi * 12.5, rel=0.01) and abs(ring_area(b)) == pytest.approx(math.pi * 25, rel=0.01) and min(p[1] for p in a) == pytest.approx(-5, abs=0.05)
    block = "0\nSECTION\n2\nBLOCKS\n0\nBLOCK\n2\nBAY\n10\n0\n20\n0\n0\nLWPOLYLINE\n8\n0\n70\n1\n10\n0\n20\n0\n10\n2\n20\n0\n10\n2\n20\n5\n10\n0\n20\n5\n0\nENDBLK\n0\nENDSEC\n"
    bays = read(raw(0, "INSERT", 8, "PARKING", 2, "BAY", 10, 0, 20, 0, 0, "INSERT", 8, "PARKING", 2, "BAY", 10, 50, 20, 0, 41, 2, 42, 2, 50, 90, before=block))
    assert sorted(round(abs(ring_area(r)), 2) for r in outlines(bays.shapes)) == [10, 40] and {s.layer for s in bays.shapes} == {"PARKING"}
    # a block that holds itself, and a grid without end
    again = block.replace("0\nENDBLK", "0\nINSERT\n8\n0\n2\nBAY\n10\n1\n20\n1\n0\nENDBLK")
    assert len(read(raw(0, "INSERT", 8, "A", 2, "BAY", 10, 0, 20, 0, before=again)).shapes) < 10
    with pytest.raises(DxfError, match="too much"):
        read(raw(0, "INSERT", 8, "A", 2, "BAY", 10, 0, 20, 0, 70, 9999, 71, 9999, before=block))


def test_odd_plots():
    box = Shape("BUILDING", [(4, 4), (8, 4), (8, 8), (4, 8)], True)
    rest = without("PLOT", "ROAD", "BUILDING")
    # a corner plot has a front on each road; behind is opposite the nearer one
    corner = taken(rest + [box, Shape("PLOT", [(0, 0), (10, 0), (10, 13), (0, 13)], True), Shape("ROAD", [(-9, -3), (30, -3)], False), Shape("ROAD", [(-2, -9), (-2, 30)], False)])
    assert (len(corner["fronts"]), corner["setbackFrontM"], corner["setbackRearM"]) == (2, 4, 2) and corner["setbackSideM"] == 5
    # a three-sided plot has a point behind, not a side: the nearest side stands for it
    three = taken(rest + [box, Shape("PLOT", [(0, 0), (12, 0), (6, 20)], True), Shape("ROAD", [(-9, -3), (30, -3)], False)])
    assert three["setbackFrontM"] == 4 and 0 < three["setbackRearM"] < 3 and 0 < three["setbackSideM"] < 3
    # over the boundary, and a courtyard that is open to the sky
    out = taken(rest + [Shape("BUILDING", [(4, 4), (13, 4), (13, 8), (4, 8)], True), Shape("PLOT", [(0, 0), (12, 0), (12, 20), (0, 20)], True), Shape("ROAD", [(-9, -3), (30, -3)], False)])
    assert out["outside"] and out["setbackSideM"] == 0 and [r["code"] for r in extra_rules(RULES, out, "HOUSE", False) if not r["ok"]] == ["DRAWN-INSIDE"]
    yard = taken(sample(LAYERS) + [Shape("BUILDING", [(4, 6), (6, 6), (6, 8), (4, 8)], True)])
    assert yard["groundCoverSqm"] == 113


def test_what_only_a_drawing_shows():
    m = {**taken(sample(LAYERS)), "heightM": 17, "builtUpSqm": 4500, "groundCoverSqm": 900, "parkingSlots": 45, "smallestSlotSqm": 9, "evSlots": 8, "rainPits": 0, "solarSqm": 100, "stairs": [1.5, 1.2], "exits": [2, 1.5]}
    rows = {r["code"]: r for r in extra_rules(RULES, m, "APARTMENT", True)}
    assert [c for c, r in rows.items() if not r["ok"]] == ["DRAWN-BAY", "DRAWN-STAIR", "DRAWN-RAIN", "DRAWN-SOLAR", "DRAWN-EV"]
    assert rows["DRAWN-EV"]["required"] == "at least 9 spaces" and rows["DRAWN-SOLAR"]["required"].startswith("at least 180 sq m")
    assert dxf.layer_key("Site|floor 1") == "FLOOR_1"

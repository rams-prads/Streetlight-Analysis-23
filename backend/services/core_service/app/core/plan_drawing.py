"""
Measures a building plan drawn on named layers (SRS BPM-FR-005): the plot and its gaps, the footprint, each floor, the height, parking, staircases, exits,
rainwater pits, solar panels and charging points. It only measures; the building rules are compared elsewhere. Layer names are the city's own.
"""
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .dxf import Drawing, DxfError, Point, Shape, layer_key, length, outlines, ring_area, tidy

ALONG = math.cos(math.radians(25))  # sides this close to parallel face the same way
SHOWN = ("PLOT", "ROAD", "BUILDING", "PARKING", "EV", "RAIN", "SOLAR", "EXIT")


def _gap(p: Point, a: Point, b: Point) -> float:
    """From a point to a side."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / size)) if size else 0.0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    def side(p: Point, q: Point, r: Point) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def _between(a: Point, b: Point, c: Point, d: Point) -> float:
    """From one side to another."""
    return 0.0 if _cross(a, b, c, d) else min(_gap(a, c, d), _gap(b, c, d), _gap(c, a, b), _gap(d, a, b))


def _sides(ring: Sequence[Point]) -> List[Tuple[Point, Point]]:
    return list(zip(ring, list(ring[1:]) + [ring[0]]))


def _inside(p: Point, ring: Sequence[Point]) -> bool:
    hit = False
    for (x1, y1), (x2, y2) in _sides(ring):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _covered(rings: List[List[Point]]) -> float:
    """The area of some outlines. One drawn inside another is open to the sky, such as a courtyard or a duct."""
    if len(rings) > 300:
        raise DxfError("One of the floors is made of too many separate outlines. Draw the outer wall of each floor as one closed line.")
    total = 0.0
    for i, ring in enumerate(rings):
        deep = sum(1 for j, other in enumerate(rings) if i != j and abs(ring_area(other)) > abs(ring_area(ring)) and _inside(ring[0], other))
        total += abs(ring_area(ring)) * (-1 if deep % 2 else 1)
    return total


def _facing(plot: List[Point], roads: List[List[Point]]) -> Tuple[List[int], List[int]]:
    """(the sides along a road, the side behind). A corner plot has two fronts; every side that is neither is at the side."""
    sides = _sides(plot)
    turn = 1 if ring_area(plot) > 0 else -1

    def outward(i: int) -> Point:
        (ax, ay), (bx, by) = sides[i]
        long = math.hypot(bx - ax, by - ay) or 1.0
        return turn * (by - ay) / long, -turn * (bx - ax) / long

    def away(i: int, road: List[Point]) -> float:
        (ax, ay), (bx, by) = sides[i]
        middle = ((ax + bx) / 2, (ay + by) / 2)
        return min(_gap(middle, p, q) for p, q in zip(road, road[1:]))
    front: List[int] = []
    first: Optional[int] = None
    for road in sorted(roads, key=lambda r: min(away(i, r) for i in range(len(sides)))):
        near = min(range(len(sides)), key=lambda i: away(i, road))
        first = near if first is None else first
        nx, ny = outward(near)
        front += [i for i in range(len(sides)) if i not in front and (i == near or (nx * outward(i)[0] + ny * outward(i)[1] > ALONG and away(i, road) < away(near, road) + 2))]
    nx, ny = outward(first)
    others = [i for i in range(len(sides)) if i not in front]
    if not others:
        return front, []
    facing = {i: nx * outward(i)[0] + ny * outward(i)[1] for i in others}
    behind = min(facing.values())
    return front, [i for i in others if facing[i] < -0.5 or (behind > -0.5 and facing[i] == behind)]


def _floors(d: Drawing, prefix: str) -> List[Dict[str, Any]]:
    """FLOOR_0, FLOOR_1 and so on; FLOOR_2_TO_5 is one drawing for four equal floors."""
    named: Dict[Tuple[int, int], List[Shape]] = {}
    for s in d.shapes:
        m = re.fullmatch(re.escape(prefix) + r"_?(\d{1,3})(?:_TO_(\d{1,3}))?", s.layer)
        if m:
            low = int(m[1])
            named.setdefault((low, int(m[2]) if m[2] else low), []).append(s)
    out: Dict[int, float] = {}
    for (low, high), shapes in sorted(named.items()):
        if high < low or high > 150:
            raise DxfError(f"The layer for floors {low} to {high} is not named rightly. Write the lower floor first.")
        area = _covered(outlines(shapes))
        for n in range(low, high + 1):
            if n in out:
                raise DxfError(f"Floor {n} is drawn on two layers. Keep one of them.")
            if area > 0:
                out[n] = round(area, 2)
    return [{"floor": n, "sqm": a} for n, a in sorted(out.items())]


def measure(d: Drawing, layers: List[Dict[str, Any]]) -> Dict[str, Any]:
    """What is on the drawing. Raises DxfError, naming the layer, where something every plan must show is missing."""
    names = {x["code"]: layer_key(x["name"]) for x in layers}
    on: Dict[str, List[Shape]] = {code: [s for s in d.shapes if s.layer == name] for code, name in names.items()}
    floors, cellars = _floors(d, names["FLOOR"]), _floors(d, names["CELLAR"])
    missing = [f"{x['name']}{'_0' if x['code'] == 'FLOOR' else ''} ({x['en'][0].lower() + x['en'][1:]})" for x in layers if x.get("need") and not (floors if x["code"] == "FLOOR" else on[x["code"]])]
    if missing:
        raise DxfError("These layers are missing or empty: " + ", ".join(missing) + f". The drawing has: {', '.join(d.layers[:12])}.")
    plots, buildings = outlines(on["PLOT"]), outlines(on["BUILDING"])
    for rings, code in ((plots, "PLOT"), (buildings, "BUILDING")):
        if not rings:
            raise DxfError(f"The outline on the layer {names[code]} is not closed. Join its ends and send it again.")
    if len(plots) > 1:
        raise DxfError(f"There are {len(plots)} outlines on the layer {names['PLOT']}. Keep only the boundary of the plot.")
    plot = plots[0]
    roads = [s.points + ([s.points[0]] if s.closed else []) for s in on["ROAD"]]
    front, rear = _facing(plot, roads)
    edges = _sides(plot)
    walls = [w for ring in buildings for w in _sides(ring)]
    if len(walls) * len(edges) > 1_000_000 or sum(len(r) for r in roads) * len(edges) > 1_000_000:
        raise DxfError("The outlines have too many corners. Draw the plot, the road and the building as simple lines.")

    def gap(which: List[int]) -> Optional[float]:
        return round(min(_between(*edges[i], *w) for i in which for w in walls), 2) if which else None
    side = [i for i in range(len(edges)) if i not in front and i not in rear]
    outside = any(not _inside(p, plot) and min(_gap(p, *e) for e in edges) > 0.02 for ring in buildings for p in ring) or any(_cross(*e, *w) and min(_gap(w[0], *e), _gap(w[1], *e)) > 0.02 for e in edges for w in walls)
    tall = max(length(s.points) for s in on["HEIGHT"])
    gaps = {"front": gap(front), "rear": gap(rear), "side": gap(side)}
    known = [g for g in gaps.values() if g is not None]
    cover = _covered(buildings)
    x0, y0 = min(p[0] for p in plot), min(p[1] for p in plot)
    x1, y1 = max(p[0] for p in plot), max(p[1] for p in plot)
    reach = max(x1 - x0, y1 - y0) / 2 + 5

    def near(s: Shape) -> bool:
        return all(x0 - reach <= x <= x1 + reach and y0 - reach <= y <= y1 + reach for x, y in s.points)
    shapes = [{"code": code, "closed": s.closed, "points": [[round(x - x0, 2), round(y - y0, 2)] for x, y in s.points]} for code in SHOWN for s in on.get(code, []) if code in ("PLOT", "BUILDING") or near(s)][:3000]
    lines = {code: sorted((round(length(s.points), 2) for s in on[code]), reverse=True) for code in ("STAIR", "EXIT")}
    return {
        "plotSqm": round(abs(ring_area(plot)), 2), "groundCoverSqm": round(cover, 2), "floorAreas": floors, "cellarAreas": cellars, "floors": len(floors), "cellars": len(cellars), "builtUpSqm": round(sum(f["sqm"] for f in floors), 2),
        "heightM": round(tall, 2), "setbackFrontM": gaps["front"] or 0.0, "setbackRearM": gaps["rear"] if gaps["rear"] is not None else min(known), "setbackSideM": gaps["side"] if gaps["side"] is not None else min(known),
        "outside": outside, "parkingSlots": len(outlines(on["PARKING"])), "smallestSlotSqm": round(min((abs(ring_area(r)) for r in outlines(on["PARKING"])), default=0), 2), "evSlots": len(outlines(on["EV"])),
        "stairs": lines["STAIR"], "exits": lines["EXIT"], "rainPits": len(outlines(on["RAIN"])), "solarSqm": round(sum(abs(ring_area(r)) for r in outlines(on["SOLAR"])), 2), "unit": d.unit,
        "shapes": shapes, "fronts": [[[round(x - x0, 2), round(y - y0, 2)] for x, y in edges[i]] for i in front],
    }


def _row(rows: List[Dict[str, Any]], at_least: str, value: float) -> Dict[str, Any]:
    """The last row that starts at or below the value (rows are in rising order)."""
    return [r for r in rows if value >= r[at_least]][-1]


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def extra_rules(rules: Dict[str, Any], m: Dict[str, Any], use: str, rain_needed: bool) -> List[Dict[str, Any]]:
    """What only a drawing can show, against the city's rules, in the form of the plan check."""
    out: List[Dict[str, Any]] = []

    def row(code: str, en: str, required: str, proposed: str, ok: bool) -> None:
        out.append({"code": f"DRAWN-{code}", "en": en, "required": required, "proposed": proposed, "ok": ok})
    row("INSIDE", "Building inside the plot", "all of it", "part of it is outside" if m["outside"] else "all of it", not m["outside"])
    if m["parkingSlots"]:
        row("BAY", "Size of each parking space", f"at least {rules['baySqm']:g} sq m", f"smallest {m['smallestSlotSqm']:g} sq m", m["smallestSlotSqm"] >= rules["baySqm"] - 0.05)
    for code, en, one, have, table in (("STAIR", "Staircases", "staircase", m["stairs"], rules["stairs"]), ("EXIT", "Fire exits", "exit", m["exits"], rules["exits"])):
        need = _row([r for r in table if use in r.get("uses", [use])], "fromHeightM", m["heightM"])
        wide = [w for w in have if w >= need["widthM"] - 0.005]
        row(code, en, f"at least {_count(need['least'], one)}, {need['widthM']:g} m wide", f"{_count(len(have), one)}" + (f", the narrowest {min(have):g} m" if have else ""), len(wide) >= need["least"])
    if rain_needed:
        row("RAIN", "Rainwater harvesting", "a pit or tank", _count(m["rainPits"], "pit") if m["rainPits"] else "none drawn", m["rainPits"] > 0)
    solar = rules["solar"]
    if use in solar["uses"] and m["builtUpSqm"] >= solar["fromBuiltUpSqm"]:
        need = round(m["groundCoverSqm"] * solar["roofPct"] / 100, 1)
        row("SOLAR", "Solar panels on the roof", f"at least {need:g} sq m ({solar['roofPct']:g}% of the roof)", f"{m['solarSqm']:g} sq m", m["solarSqm"] >= need - 0.05)
    ev = rules["ev"]
    if m["parkingSlots"] >= ev["fromSlots"]:
        need = math.ceil(m["parkingSlots"] * ev["pct"] / 100)
        row("EV", "Parking with a charging point", f"at least {_count(need, 'space')}", _count(m["evSlots"], "space"), m["evSlots"] >= need)
    return out


def sample(layers: List[Dict[str, Any]]) -> List[Shape]:
    """A plan that meets the sample rules for a house of three floors, on the city's own layers: what the office gives a draughtsman to start from. In metres."""
    name = {x["code"]: x["name"] for x in layers}

    def box(code: str, x: float, y: float, w: float, h: float, after: str = "") -> Shape:
        return Shape(name[code] + after, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)

    def line(code: str, *points: Point) -> Shape:
        return Shape(name[code], list(points), False)
    return [box("PLOT", 0, 0, 12, 18), line("ROAD", (-4, -4.5), (16, -4.5)), box("BUILDING", 1.5, 3, 9, 13), line("EXIT", (5, 3), (6.2, 3)), box("PARKING", 1.6, 3.2, 2.5, 5), box("RAIN", 9, 0.6, 1.5, 1.5), box("SOLAR", 2.5, 9, 6, 4),
            box("FLOOR", 20, 3, 9, 13, "_0"), box("FLOOR", 32, 3, 9, 13, "_1_TO_2"), line("STAIR", (21, 12), (22.2, 12)), line("HEIGHT", (46, 0), (46, 9))]

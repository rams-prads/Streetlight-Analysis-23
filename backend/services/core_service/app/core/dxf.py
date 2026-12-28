"""
Reads the shapes of a DXF drawing saved as text (SRS BPM-FR-005): lines, polylines, circles, arcs, ellipses and blocks, on the layers a city names. Nothing
else in the file is looked at. DWG and binary DXF are closed or packed formats this cannot read; both say how to save the drawing instead.

Everything is bounded: a file can name blocks inside blocks, and a small one could otherwise unfold into millions of shapes.
"""
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

Point = Tuple[float, float]
Tags = List[Tuple[int, str]]

UNITS = {"M": 1.0, "CM": 0.01, "MM": 0.001, "FT": 0.3048, "IN": 0.0254}
UNIT_NAMES = {"M": "metres", "CM": "centimetres", "MM": "millimetres", "FT": "feet", "IN": "inches"}
INSUNITS = {1: "IN", 2: "FT", 4: "MM", 5: "CM", 6: "M"}
MAX_SHAPES, MAX_POINTS, MAX_DEPTH, MAX_STEPS = 20_000, 200_000, 6, 200_000
TOUCH_M = 0.005  # ends this close are the same corner


class DxfError(ValueError):
    """What is wrong with a drawing, in words for the person who sent it."""


@dataclass
class Shape:
    layer: str
    points: List[Point]
    closed: bool


@dataclass
class Drawing:
    unit: str
    shapes: List[Shape]
    layers: List[str]  # every layer something is drawn on, as it is named in the file


def layer_key(name: str) -> str:
    """PLOT, plot and site|Plot are the same layer; so are FLOOR 1, FLOOR-1 and FLOOR_1."""
    return name.split("|")[-1].split("$")[-1].strip().upper().replace(" ", "_").replace("-", "_")


def _pairs(text: str) -> Tags:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    out: Tags = []
    try:
        for i in range(0, len(lines) - 1, 2):
            code = int(lines[i])
            if code != 999:  # a comment
                out.append((code, lines[i + 1].strip()))
    except ValueError:
        raise DxfError("This file is damaged, or it is not a DXF drawing. Save it again as DXF and send that.")
    return out


def _num(tags: Tags, code: int, default: float = 0.0) -> float:
    for c, v in tags:
        if c == code:
            return _float(v)
    return default


def _float(v: str) -> float:
    try:
        n = float(v)
    except ValueError:
        raise DxfError("One of the measures in the drawing cannot be read. Save it again as DXF and send that.")
    if not math.isfinite(n) or abs(n) > 1e12:
        raise DxfError("One of the measures in the drawing cannot be read. Save it again as DXF and send that.")
    return n


def _text(tags: Tags, code: int, default: str = "") -> str:
    return next((v for c, v in tags if c == code), default)


def _vertices(tags: Tags) -> List[Tuple[float, float, float]]:
    """(x, y, bulge) of a light polyline."""
    out: List[List[float]] = []
    for c, v in tags:
        if c == 10:
            out.append([_float(v), 0.0, 0.0])
        elif out and c in (20, 42):
            out[-1][1 if c == 20 else 2] = _float(v)
    return [(x, y, b) for x, y, b in out]


def _curve(centre: Point, rx: float, ry: float, start: float, sweep: float) -> List[Point]:
    n = max(2, math.ceil(abs(sweep) / (math.pi / 18)))
    return [(centre[0] + rx * math.cos(start + sweep * k / n), centre[1] + ry * math.sin(start + sweep * k / n)) for k in range(n + 1)]


def _bent(points: List[Tuple[float, float, float]], closed: bool) -> List[Point]:
    """A polyline with its curved sides drawn out. A side's bulge is the tangent of a quarter of its angle."""
    out: List[Point] = []
    for i, (x, y, b) in enumerate(points):
        out.append((x, y))
        if not b or (i == len(points) - 1 and not closed):
            continue
        qx, qy, _ = points[(i + 1) % len(points)]
        k = (1 - b * b) / (4 * b)
        cx, cy = (x + qx) / 2 - (qy - y) * k, (y + qy) / 2 + (qx - x) * k
        r = math.hypot(x - cx, y - cy)
        out += _curve((cx, cy), r, r, math.atan2(y - cy, x - cx), 4 * math.atan(b))[1:-1]
    return out


def _entity(kind: str, tags: Tags, vertices: List[Tags]) -> Optional[Tuple[List[Point], bool]]:
    if kind == "LINE":
        pts, closed = [(_num(tags, 10), _num(tags, 20)), (_num(tags, 11), _num(tags, 21))], False
    elif kind in ("LWPOLYLINE", "POLYLINE"):
        flags = int(_num(tags, 70))
        closed = bool(flags & 1)
        if kind == "LWPOLYLINE":
            raw = _vertices(tags)
        else:
            if flags & 80:  # a mesh, not an outline
                return None
            raw = [(_num(v, 10), _num(v, 20), _num(v, 42)) for v in vertices if not int(_num(v, 70)) & 16]
        pts = _bent(raw, closed)
    elif kind == "CIRCLE":
        r = _num(tags, 40)
        pts, closed = _curve((_num(tags, 10), _num(tags, 20)), r, r, 0, 2 * math.pi)[:-1], True
    elif kind == "ARC":
        r, a, b = _num(tags, 40), math.radians(_num(tags, 50)), math.radians(_num(tags, 51))
        pts, closed = _curve((_num(tags, 10), _num(tags, 20)), r, r, a, (b - a) % (2 * math.pi) or 2 * math.pi), False
    elif kind == "ELLIPSE":
        mx, my, ratio = _num(tags, 11), _num(tags, 21), _num(tags, 40, 1)
        a, b, long, turn = _num(tags, 41), _num(tags, 42, 2 * math.pi), math.hypot(mx, my), math.atan2(my, mx)
        flat = _curve((0, 0), long, long * ratio, a, (b - a) % (2 * math.pi) or 2 * math.pi)
        x, y = _num(tags, 10), _num(tags, 20)
        pts, closed = [(x + p * math.cos(turn) - q * math.sin(turn), y + p * math.sin(turn) + q * math.cos(turn)) for p, q in flat], False
    else:
        return None
    if _num(tags, 230, 1) < 0:  # drawn from behind, as a mirrored block is
        pts = [(-x, y) for x, y in pts]
    return pts, closed


def _split(tags: Tags) -> List[Tuple[str, Tags, List[Tags]]]:
    """The things of a section: (what it is, its own tags, the corners of an old polyline)."""
    out: List[Tuple[str, Tags, List[Tags]]] = []
    for code, value in tags:
        if code == 0:
            if value == "VERTEX" and out and out[-1][0] == "POLYLINE":
                out[-1][2].append([])
            elif value != "SEQEND":
                out.append((value, [], []))
            else:
                out.append(("SEQEND", [], []))
        elif out:
            (out[-1][2][-1] if out[-1][2] else out[-1][1]).append((code, value))
    return out


def read(data: bytes, unit: Optional[str] = None) -> Drawing:
    """The shapes of a drawing in metres. `unit` is used where the file does not say its own."""
    if data[:4] == b"AC10":
        raise DxfError("This is a DWG file, which only AutoCAD can read. In AutoCAD choose Save As, then AutoCAD DXF, and send that file.")
    if data[:22] == b"AutoCAD Binary DXF\r\n\x1a\x00":
        raise DxfError("This DXF is saved in binary form. Save it as an ordinary (ASCII) DXF and send that file.")
    head = data[:2000].decode("utf-8", "replace").upper()
    if "SECTION" not in head:
        raise DxfError("This is not a DXF drawing. Save the plan as DXF and send that file.")
    text = data.decode("utf-8", "replace")
    sections: Dict[str, Tags] = {}
    name, body = "", []  # type: str, Tags
    opened = False
    for code, value in _pairs(text):
        if code == 0 and value == "SECTION":
            opened, name, body = True, "", []
        elif code == 0 and value == "ENDSEC":
            sections[name], opened = body, False
        elif opened and not name and code == 2:
            name = value.upper()
        elif opened:
            body.append((code, value))
    if "ENTITIES" not in sections:
        raise DxfError("Nothing is drawn in this file.")

    header, own = sections.get("HEADER", []), None
    for i, (code, value) in enumerate(header[:-1]):
        if code == 9 and value == "$INSUNITS":
            own = INSUNITS.get(int(_float(header[i + 1][1])))
    used = own or (unit if unit in UNITS else None)
    if used is None:
        raise DxfError("The drawing does not say which unit it is drawn in. Choose the unit and send it again.")
    scale = UNITS[used]

    blocks: Dict[str, Tuple[Point, List[Tuple[str, Tags, List[Tags]]]]] = {}
    current: Optional[str] = None
    for kind, tags, vertices in _split(sections.get("BLOCKS", [])):
        if kind == "BLOCK":
            current = _text(tags, 2).upper()
            blocks[current] = ((_num(tags, 10), _num(tags, 20)), [])
        elif kind == "ENDBLK":
            current = None
        elif current is not None:
            blocks[current][1].append((kind, tags, vertices))

    shapes: List[Shape] = []
    seen: Dict[str, str] = {}
    count = {"steps": 0, "points": 0}

    def draw(items: Iterable[Tuple[str, Tags, List[Tags]]], move, layer_of_block: Optional[str], depth: int) -> None:
        for kind, tags, vertices in items:
            count["steps"] += 1
            if count["steps"] > MAX_STEPS:
                raise DxfError("This drawing has too much in it. Keep only the layers the check needs and send it again.")
            if int(_num(tags, 67)) == 1:  # the paper around the drawing
                continue
            layer = _text(tags, 8, "0")
            if layer == "0" and layer_of_block:  # what a block draws on layer 0 belongs to the layer the block is put on
                layer = layer_of_block
            if kind == "INSERT":
                block = blocks.get(_text(tags, 2).upper())
                if block is None or depth >= MAX_DEPTH:
                    continue
                (bx, by), inner = block
                sx, sy, turn = _num(tags, 41, 1) or 1, _num(tags, 42, 1) or 1, math.radians(_num(tags, 50))
                x, y, back = _num(tags, 10), _num(tags, 20), -1 if _num(tags, 230, 1) < 0 else 1
                cos, sin = math.cos(turn), math.sin(turn)
                across, down = max(1, int(_num(tags, 70, 1))), max(1, int(_num(tags, 71, 1)))
                if across * down > 5000:
                    raise DxfError("This drawing has too much in it. Keep only the layers the check needs and send it again.")
                for i in range(across):
                    for j in range(down):
                        gx, gy = i * _num(tags, 44), j * _num(tags, 45)

                        def place(p: Point, gx=gx, gy=gy) -> Point:
                            u, v = (p[0] - bx) * sx + gx, (p[1] - by) * sy + gy
                            return move((back * (x + u * cos - v * sin), y + u * sin + v * cos))
                        draw(inner, place, layer, depth + 1)
                continue
            got = _entity(kind, tags, vertices)
            if got is None or len(got[0]) < 2:
                continue
            pts = [move(p) for p in got[0]]
            count["points"] += len(pts)
            if len(shapes) >= MAX_SHAPES or count["points"] > MAX_POINTS:
                raise DxfError("This drawing has too much in it. Keep only the layers the check needs and send it again.")
            seen.setdefault(layer_key(layer), layer)
            shapes.append(Shape(layer_key(layer), [(p[0] * scale, p[1] * scale) for p in pts], got[1]))
    draw(_split(sections["ENTITIES"]), lambda p: p, None, 0)
    if not shapes:
        raise DxfError("Nothing is drawn in this file.")
    return Drawing(used, shapes, sorted(seen.values()))


# ------------------------------------------------------------------------------------------------
# Outlines
# ------------------------------------------------------------------------------------------------

def length(points: Sequence[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def ring_area(ring: Sequence[Point]) -> float:
    if not ring:
        return 0.0
    x0, y0 = ring[0]  # near the origin: a drawing in map coordinates has figures too large to multiply without losing metres
    return sum((a[0] - x0) * (b[1] - y0) - (b[0] - x0) * (a[1] - y0) for a, b in zip(ring, list(ring[1:]) + [ring[0]])) / 2


def _same(p: Point, q: Point) -> bool:
    return abs(p[0] - q[0]) <= TOUCH_M and abs(p[1] - q[1]) <= TOUCH_M


def tidy(ring: List[Point]) -> List[Point]:
    """An outline without repeated corners."""
    out: List[Point] = []
    for p in ring:
        if not out or not _same(p, out[-1]):
            out.append(p)
    while len(out) > 1 and _same(out[0], out[-1]):
        out.pop()
    return out


def outlines(shapes: Iterable[Shape]) -> List[List[Point]]:
    """The closed outlines among some shapes. Separate lines that meet end to end make one too; the same outline drawn twice counts once."""
    rings: List[List[Point]] = []
    open_: List[List[Point]] = []
    for s in shapes:
        ring = tidy(s.points)
        if s.closed or (len(s.points) > 3 and _same(s.points[0], s.points[-1])):
            rings.append(ring)
        elif len(ring) >= 2:
            open_.append(ring)

    def corner(p: Point) -> Tuple[int, int]:
        return round(p[0] / TOUCH_M / 2), round(p[1] / TOUCH_M / 2)
    ends: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for i, line in enumerate(open_):
        ends[corner(line[0])].append(i)
        ends[corner(line[-1])].append(i)

    def beside(p: Point) -> List[int]:
        x, y = corner(p)
        return [i for dx in (-1, 0, 1) for dy in (-1, 0, 1) for i in ends.get((x + dx, y + dy), ())]
    left = set(range(len(open_)))
    for start in range(len(open_)):
        if start not in left:
            continue
        left.discard(start)
        path = list(open_[start])
        while not _same(path[0], path[-1]):
            nxt = next((i for i in beside(path[-1]) if i in left and (_same(open_[i][0], path[-1]) or _same(open_[i][-1], path[-1]))), None)
            if nxt is None:
                break
            left.discard(nxt)
            path += (open_[nxt] if _same(open_[nxt][0], path[-1]) else open_[nxt][::-1])[1:]
        if len(path) > 3 and _same(path[0], path[-1]):
            rings.append(tidy(path))
    out, known = [], set()
    for ring in rings:
        size = abs(ring_area(ring))
        if len(ring) < 3 or size < 0.01:
            continue
        mark = (round(size, 2), round(sum(p[0] for p in ring) / len(ring), 2), round(sum(p[1] for p in ring) / len(ring), 2))
        if mark not in known:
            known.add(mark)
            out.append(ring)
    return out


# ------------------------------------------------------------------------------------------------
# Writing one: the sample the city offers, and the drawings the tests read
# ------------------------------------------------------------------------------------------------

def write(shapes: Iterable[Shape], unit: Optional[str] = "M") -> str:
    """A small DXF of polylines, as AutoCAD opens it. `shapes` are in the unit that is written."""
    out: List[str] = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1015"]
    if unit:
        out += ["9", "$INSUNITS", "70", str(next(k for k, v in INSUNITS.items() if v == unit))]
    out += ["0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for s in shapes:
        out += ["0", "LWPOLYLINE", "100", "AcDbEntity", "8", s.layer, "100", "AcDbPolyline", "90", str(len(s.points)), "70", "1" if s.closed else "0"]
        for x, y in s.points:
            out += ["10", f"{x:.4f}", "20", f"{y:.4f}"]
    return "\n".join(out + ["0", "ENDSEC", "0", "EOF", ""])

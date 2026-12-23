"""
Small plane-geometry helpers for the City Map, on GeoJSON in WGS84 (lng, lat). City-sized areas only: distances use a local
flat-earth approximation, which is well within a metre over a few kilometres. PostGIS replaces these when the database moves.
"""
import math
from typing import Iterable, List, Optional, Sequence, Tuple

Point = Tuple[float, float]  # (lng, lat)
BBox = Tuple[float, float, float, float]  # min_lng, min_lat, max_lng, max_lat

M_PER_DEG_LAT = 111_320.0


def m_per_deg_lng(lat: float) -> float:
    return M_PER_DEG_LAT * math.cos(math.radians(lat))


def distance_m(a: Point, b: Point) -> float:
    lat = (a[1] + b[1]) / 2
    return math.hypot((a[0] - b[0]) * m_per_deg_lng(lat), (a[1] - b[1]) * M_PER_DEG_LAT)


def rectangle(lng: float, lat: float, width_m: float, depth_m: float) -> dict:
    """An axis-aligned rectangle of the given size, centred on a point."""
    dx = width_m / 2 / m_per_deg_lng(lat)
    dy = depth_m / 2 / M_PER_DEG_LAT
    ring = [[lng - dx, lat - dy], [lng + dx, lat - dy], [lng + dx, lat + dy], [lng - dx, lat + dy], [lng - dx, lat - dy]]
    return {"type": "Polygon", "coordinates": [_round_ring(ring)]}


def convex_hull(points: Iterable[Point]) -> List[Point]:
    """Andrew's monotone chain; returns the hull counter-clockwise, without repeating the first point."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o: Point, a: Point, b: Point) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: List[Point] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: List[Point] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def padded_outline(points: Sequence[Point], pad_m: float, segments: int = 8) -> Optional[dict]:
    """
    An outline around a set of points with a margin: the convex hull of a small circle around every hull point. Used to draw an
    approximate boundary (a ward from its properties and connections) where no surveyed one exists yet.
    """
    if not points:
        return None
    hull = convex_hull(points)
    lat0 = sum(p[1] for p in hull) / len(hull)
    dx, dy = pad_m / m_per_deg_lng(lat0), pad_m / M_PER_DEG_LAT
    ring_pts = []
    for (x, y) in hull:
        for k in range(segments):
            t = 2 * math.pi * k / segments
            ring_pts.append((x + dx * math.cos(t), y + dy * math.sin(t)))
    ring = [list(p) for p in convex_hull(ring_pts)]
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [_round_ring(ring)]}


def polygons(geom: dict) -> List[List[List[List[float]]]]:
    """Every polygon of a Polygon or MultiPolygon, as lists of rings."""
    if not geom:
        return []
    if geom.get("type") == "Polygon":
        return [geom["coordinates"]]
    if geom.get("type") == "MultiPolygon":
        return list(geom["coordinates"])
    return []


def bbox(geom: dict) -> Optional[BBox]:
    xs: List[float] = []
    ys: List[float] = []
    if geom.get("type") == "Point":
        x, y = geom["coordinates"][:2]
        return (x, y, x, y)
    for poly in polygons(geom):
        for ring in poly:
            for x, y in (c[:2] for c in ring):
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def merge_bbox(boxes: Iterable[Optional[BBox]]) -> Optional[BBox]:
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def bbox_overlaps(a: Optional[BBox], b: Optional[BBox]) -> bool:
    if a is None or b is None:
        return True
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def _in_ring(x: float, y: float, ring: Sequence[Sequence[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-30) + xi:
            inside = not inside
        j = i
    return inside


def contains(geom: dict, lng: float, lat: float) -> bool:
    """True when the point is inside the polygon (outer ring, minus holes)."""
    for poly in polygons(geom):
        if poly and _in_ring(lng, lat, poly[0]) and not any(_in_ring(lng, lat, hole) for hole in poly[1:]):
            return True
    return False


def line_distance_m(geom: dict, lng: float, lat: float) -> float:
    """Metres from a point to the nearest part of a LineString or MultiLineString; infinity for anything else."""
    kind, coords = geom.get("type"), geom.get("coordinates") or []
    lines = [coords] if kind == "LineString" else coords if kind == "MultiLineString" else []
    kx, ky = m_per_deg_lng(lat), M_PER_DEG_LAT
    best = float("inf")
    for line in lines:
        for a, b in zip(line, line[1:]):
            ax, ay, bx, by = (a[0] - lng) * kx, (a[1] - lat) * ky, (b[0] - lng) * kx, (b[1] - lat) * ky
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1e-12)))
            best = min(best, ((ax + t * dx) ** 2 + (ay + t * dy) ** 2) ** 0.5)
    return best


def line_bbox(geom: dict) -> Optional[BBox]:
    kind, coords = geom.get("type"), geom.get("coordinates") or []
    lines = [coords] if kind == "LineString" else coords if kind == "MultiLineString" else []
    pts = [c for line in lines for c in line]
    if not pts:
        return None
    return (min(c[0] for c in pts), min(c[1] for c in pts), max(c[0] for c in pts), max(c[1] for c in pts))


def distance_to_m(geom: dict, lng: float, lat: float) -> float:
    """Metres from a point to the polygon: 0 inside it, else to its nearest edge (flat-earth, fine at city scale)."""
    if contains(geom, lng, lat):
        return 0.0
    kx, ky = m_per_deg_lng(lat), M_PER_DEG_LAT
    best = float("inf")
    for poly in polygons(geom):
        for ring in poly:
            for a, b in zip(ring, ring[1:]):
                ax, ay, bx, by = (a[0] - lng) * kx, (a[1] - lat) * ky, (b[0] - lng) * kx, (b[1] - lat) * ky
                dx, dy = bx - ax, by - ay
                t = max(0.0, min(1.0, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1e-12)))
                best = min(best, ((ax + t * dx) ** 2 + (ay + t * dy) ** 2) ** 0.5)
    return best


def along(line: Sequence[Sequence[float]], fraction: float) -> Point:
    """The point a fraction of the way along a line of [lng, lat] corners."""
    lengths = [distance_m((a[0], a[1]), (b[0], b[1])) for a, b in zip(line, line[1:])]
    want = max(0.0, min(1.0, fraction)) * sum(lengths)
    for (a, b), length in zip(zip(line, line[1:]), lengths):
        if want <= length and length:
            t = want / length
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        want -= length
    return (line[-1][0], line[-1][1])


def centroid(geom: dict) -> Optional[Point]:
    """The average of the outer ring's corners: enough to place a label or a pin."""
    for poly in polygons(geom):
        ring = poly[0][:-1] if poly and len(poly[0]) > 1 else []
        if ring:
            return (sum(c[0] for c in ring) / len(ring), sum(c[1] for c in ring) / len(ring))
    return None


def valid_polygon(geom: dict) -> bool:
    try:
        polys = polygons(geom)
        return bool(polys) and all(len(ring) >= 4 and all(len(c) >= 2 and -180 <= c[0] <= 180 and -90 <= c[1] <= 90 for c in ring)
                                   for poly in polys for ring in poly)
    except (TypeError, KeyError, IndexError):
        return False


def parse_bbox(text: Optional[str]) -> Optional[BBox]:
    """'minLng,minLat,maxLng,maxLat' from a query string; None when absent or not four numbers."""
    if not text:
        return None
    try:
        parts = [float(p) for p in text.split(",")]
    except ValueError:
        return None
    return tuple(parts) if len(parts) == 4 else None  # type: ignore[return-value]


def _round_ring(ring: List[List[float]]) -> List[List[float]]:
    return [[round(x, 7), round(y, 7)] for x, y in ring]


def _plane(geom: dict) -> Tuple[float, float, float, float]:
    """Origin and scale to work in metres near a shape."""
    x0, y0 = bbox(geom)[:2]
    return x0, y0, m_per_deg_lng(y0), M_PER_DEG_LAT


def _ring_area(ring: Sequence[Sequence[float]]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, list(ring[1:]) + [ring[0]])) / 2


def area_m2(geom: dict) -> float:
    if not polygons(geom):
        return 0.0
    x0, y0, kx, ky = _plane(geom)
    total = 0.0
    for poly in polygons(geom):
        rings = [abs(_ring_area([((c[0] - x0) * kx, (c[1] - y0) * ky) for c in ring[:-1]])) for ring in poly]
        total += rings[0] - sum(rings[1:])
    return total


def split_polygon(geom: dict, start: Point, end: Point) -> List[dict]:
    """
    Cuts a plot along the straight line through two points. Empty when the line misses it. For plots without holes; a strongly dented
    plot may give a piece whose parts are joined along the cut, which has the right area.
    """
    polys = polygons(geom)
    if len(polys) != 1 or len(polys[0]) != 1 or start == end:
        return []
    x0, y0, kx, ky = _plane(geom)
    ring = [((c[0] - x0) * kx, (c[1] - y0) * ky) for c in polys[0][0][:-1]]
    ax, ay, bx, by = (start[0] - x0) * kx, (start[1] - y0) * ky, (end[0] - x0) * kx, (end[1] - y0) * ky
    side = [(bx - ax) * (y - ay) - (by - ay) * (x - ax) for x, y in ring]
    out = []
    for sign in (1, -1):
        piece: List[Point] = []
        for i, p in enumerate(ring):
            q, sp, sq = ring[(i + 1) % len(ring)], side[i] * sign, side[(i + 1) % len(ring)] * sign
            if sp >= 0:
                piece.append(p)
            if sp * sq < 0:
                t = sp / (sp - sq)
                piece.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
        if len(piece) >= 3 and abs(_ring_area(piece)) > 1.0:
            coords = [[round(x / kx + x0, 7), round(y / ky + y0, 7)] for x, y in piece]
            out.append({"type": "Polygon", "coordinates": [coords + [coords[0]]]})
    return out if len(out) == 2 else []


def join_polygons(geoms: Sequence[dict], snap_m: float = 0.5) -> Tuple[dict, bool]:
    """
    Joins plots that touch, by dropping the boundary they share. Returns the shape and whether it is one piece; plots that do not touch
    come back together as a MultiPolygon.
    """
    everything = {"type": "MultiPolygon", "coordinates": [p for g in geoms for p in polygons(g)]}
    x0, y0, kx, ky = _plane(everything)
    corners: List[Point] = []

    def snapped(c) -> int:
        x, y = (c[0] - x0) * kx, (c[1] - y0) * ky
        for i, (px, py) in enumerate(corners):
            if math.hypot(px - x, py - y) <= snap_m:
                return i
        corners.append((x, y))
        return len(corners) - 1

    rings = []
    for poly in everything["coordinates"]:
        ring = [snapped(c) for c in poly[0][:-1]]
        ring = [a for i, a in enumerate(ring) if a != ring[i - 1]]
        rings.append(ring if _ring_area([corners[i] for i in ring]) > 0 else ring[::-1])
    edges: List[Tuple[int, int]] = []
    for ring in rings:
        for a, b in zip(ring, ring[1:] + ring[:1]):
            (px, py), (qx, qy) = corners[a], corners[b]
            length = math.hypot(qx - px, qy - py)
            on = []
            for i, (cx, cy) in enumerate(corners):  # a corner of the other plot part-way along this side
                t = ((cx - px) * (qx - px) + (cy - py) * (qy - py)) / (length * length)
                if i not in (a, b) and 0 < t < 1 and abs((qx - px) * (cy - py) - (qy - py) * (cx - px)) / length <= snap_m:
                    on.append((t, i))
            stops = [a, *(i for _, i in sorted(on)), b]
            for edge in zip(stops, stops[1:]):
                if edge[::-1] in edges:
                    edges.remove(edge[::-1])
                else:
                    edges.append(edge)
    loops = []
    while edges:
        a, b = edges.pop(0)
        loop = [a]
        while b != loop[0]:
            nxt = next((e for e in edges if e[0] == b), None)
            if nxt is None:
                return everything, False
            edges.remove(nxt)
            loop.append(b)
            b = nxt[1]
        loops.append(loop)
    if len(loops) != 1:
        return everything, False
    coords = [[round(corners[i][0] / kx + x0, 7), round(corners[i][1] / ky + y0, 7)] for i in loops[0]]
    return {"type": "Polygon", "coordinates": [coords + [coords[0]]]}, True


def nearest_bearing(geom: dict, lng: float, lat: float) -> float:
    """Direction (0 to 180 degrees) of the part of a line nearest to a point."""
    lines = [geom["coordinates"]] if geom.get("type") == "LineString" else geom.get("coordinates") or []
    parts = [(line_distance_m({"type": "LineString", "coordinates": [a, b]}, lng, lat), a, b) for line in lines for a, b in zip(line, line[1:])]
    _, a, b = min(parts, key=lambda p: p[0])
    return math.degrees(math.atan2((b[1] - a[1]) * M_PER_DEG_LAT, (b[0] - a[0]) * m_per_deg_lng(lat))) % 180


def angle_between(a: float, b: float) -> float:
    d = abs(a - b) % 180
    return min(d, 180 - d)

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

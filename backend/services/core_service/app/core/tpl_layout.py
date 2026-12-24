"""
Plots on paper (SRS TPL-FR-007, 010): draws equal plots and their roads on a site, cuts a plot into equal parts, and measures a layout against the city's
rules. Pure functions on GeoJSON, in metres on a plane turned to the site's longest side.
"""
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.core import geo
from app.core.tpl_calc import metres, sqm

Point = Tuple[float, float]
#: pieces that go to the city when a layout is finished
GIVEN = ("OPEN_SPACE", "AMENITY", "ROAD", "UTILITY")
PIECE_NAMES = {"PLOT": ("Plot", "ప్లాటు"), "OPEN_SPACE": ("Open space", "ఖాళీ స్థలం"), "AMENITY": ("Site for public use", "ప్రజా అవసరాల స్థలం"), "ROAD": ("Road", "రోడ్డు"), "UTILITY": ("Utility site", "సదుపాయాల స్థలం")}
TOUCH_M = 1.5  # drawn lines never meet exactly


class Frame:
    """A flat plane in metres, turned so that a shape's longest side runs along x."""

    def __init__(self, geom: dict):
        rings = geo.polygons(geom)
        if len(rings) != 1 or len(rings[0]) != 1:
            raise ValueError("The land must be one piece without holes.")
        self.x0, self.y0, self.kx, self.ky = geo._plane(geom)
        flat = [((c[0] - self.x0) * self.kx, (c[1] - self.y0) * self.ky) for c in rings[0][0][:-1]]
        a, b = max(zip(flat, flat[1:] + flat[:1]), key=lambda s: math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]))
        t = math.atan2(b[1] - a[1], b[0] - a[0])
        self.cos, self.sin = math.cos(t), math.sin(t)
        self.ring = [self._turn(p) for p in flat]
        xs, ys = [p[0] for p in self.ring], [p[1] for p in self.ring]
        self.box = (min(xs), min(ys), max(xs), max(ys))
        self.area = abs(geo._ring_area(self.ring))

    def _turn(self, p: Point) -> Point:
        return p[0] * self.cos + p[1] * self.sin, -p[0] * self.sin + p[1] * self.cos

    def here(self, p: Sequence[float]) -> Point:
        return self._turn(((p[0] - self.x0) * self.kx, (p[1] - self.y0) * self.ky))

    def cut(self, x1: float, y1: float, x2: float, y2: float) -> List[Point]:
        """What of the land lies in a box."""
        return geo._clip(self.ring, [(x1, y1), (x2, y1), (x2, y2), (x1, y2)])

    def back(self, ring: Sequence[Point]) -> dict:
        out = []
        for x, y in ring:
            u, v = x * self.cos - y * self.sin, x * self.sin + y * self.cos
            out.append([round(u / self.kx + self.x0, 7), round(v / self.ky + self.y0, 7)])
        return {"type": "Polygon", "coordinates": [out + [out[0]]]}


def size_of(ring: Sequence[Point]) -> float:
    return abs(geo._ring_area(list(ring))) if len(ring) >= 3 else 0.0


def cut_equal(geom: dict, parts: int) -> List[dict]:
    """Cuts a plot into parts of the same size, side by side along its longest side."""
    f = Frame(geom)
    x1, y1, x2, y2 = f.box
    edges = [x1]
    for i in range(1, parts):
        low, high = edges[-1], x2
        for _ in range(48):
            mid = (low + high) / 2
            low, high = (mid, high) if size_of(f.cut(x1, y1, mid, y2)) < f.area * i / parts else (low, mid)
        edges.append((low + high) / 2)
    edges.append(x2)
    return [f.back(f.cut(a, y1, b, y2)) for a, b in zip(edges, edges[1:])]


def draw_plots(site: dict, front_m: float, depth_m: float, road_m: float, open_percent: float, amenity_percent: float, approach: Optional[Point] = None) -> List[Dict[str, Any]]:
    """
    A first drawing of a layout: rows of equal plots on both sides of roads, all joined by one road along the side nearest the approach. The far end is left as
    open space and as a site for public use, as much as the rules ask. A surveyor's own drawing always replaces it.
    """
    f = Frame(site)
    x1, y1, x2, y2 = f.box
    at_right = approach is not None and abs(f.here(approach)[0] - x2) < abs(f.here(approach)[0] - x1)
    spine = (x2 - road_m, x2) if at_right else (x1, x1 + road_m)
    near, far = (spine[0], x1) if at_right else (spine[1], x2)
    # as many rows as fit, two to a road; what is left over makes the plots a little deeper, so no strip is wasted
    high, long = y2 - y1, abs(far - near)
    count = max((n for n in range(1, 200) if n * depth_m + (n + 1) // 2 * road_m <= high + 0.05), default=0)
    if not count or long < front_m:
        raise ValueError(f"The land is too narrow for a {road_m:g} m road and plots {front_m:g} m by {depth_m:g} m.")
    deep, across = (high - (count + 1) // 2 * road_m) / count, max(1, int(long / front_m + 0.02))
    step = (far - near) / across
    out: List[Dict[str, Any]] = []
    roads: List[List[Point]] = [f.cut(spine[0], y1, spine[1], y2)]
    rows: List[Tuple[float, float]] = []
    y = y1
    for n in range(count):
        rows.append((y, y + deep))
        y += deep
        if n % 2 == 0:
            roads.append(f.cut(min(near, far), y, max(near, far), y + road_m))
            y += road_m
    cells = []  # row, place in it, from, to, outline: in order from the road that joins them all
    for n, (a, b) in enumerate(rows):
        for i in range(across):
            u, v = near + step * i, near + step * (i + 1)
            ring = f.cut(min(u, v), a, max(u, v), b)
            if size_of(ring) >= 1:
                cells.append((n, i, min(u, v), max(u, v), ring))
    full = abs(step) * deep
    left = [c for c in cells if size_of(c[4]) < full * 0.6]
    whole = [c for c in cells if size_of(c[4]) >= full * 0.6]
    taken: List[Tuple[str, List[Any]]] = []
    for kind, percent in (("OPEN_SPACE", open_percent), ("AMENITY", amenity_percent)):
        need = f.area * percent / 100 - (sum(size_of(c[4]) for c in left) if kind == "OPEN_SPACE" else 0)
        order = sorted(whole, key=lambda c: (-c[0], -c[1]))
        got: List[Any] = []
        while need > 0.01 and order and len(whole) > 2:
            c = order.pop(0)
            whole.remove(c)
            got.append(c)
            need -= size_of(c[4])
        taken.append((kind, got))
    for i, c in enumerate(sorted(whole, key=lambda c: (c[0], c[1])), start=1):
        out.append(_piece(str(i), "PLOT", f, c[4]))
    for kind, got in taken:
        letter, i = ("P", 0) if kind == "OPEN_SPACE" else ("A", 0)
        for n in sorted({c[0] for c in got}):  # side by side in one row: one piece
            run = [c for c in got if c[0] == n]
            i += 1
            out.append(_piece(f"{letter}{i}", kind, f, f.cut(min(c[2] for c in run), rows[n][0], max(c[3] for c in run), rows[n][1])))
        if kind == "OPEN_SPACE":
            for c in left:
                if size_of(c[4]) >= 15:
                    i += 1
                    out.append(_piece(f"{letter}{i}", kind, f, c[4]))
    for i, ring in enumerate([r for r in roads if size_of(r) >= 5], start=1):
        out.append({**_piece(f"R{i}", "ROAD", f, ring), "widthM": float(road_m)})
    return out


def _piece(no: str, kind: str, f: Frame, ring: Sequence[Point]) -> Dict[str, Any]:
    return {"plotNo": no, "kind": kind, "geometry": f.back(ring), "areaSqm": round(size_of(ring), 2), "widthM": None}


KIND_WORDS = {"": "PLOT", "PLOT": "PLOT", "RESIDENTIAL": "PLOT", "OPEN": "OPEN_SPACE", "OPEN_SPACE": "OPEN_SPACE", "PARK": "OPEN_SPACE", "AMENITY": "AMENITY", "SOCIAL_INFRASTRUCTURE": "AMENITY", "ROAD": "ROAD", "STREET": "ROAD", "UTILITY": "UTILITY"}


def read_drawing(features: Iterable[Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """A surveyor's drawing saved as GeoJSON: each shape has a number (plot_no) and says what it is (kind), a road also how wide (width_m)."""
    out, problems, seen = [], [], set()
    for i, feat in enumerate(features, start=1):
        props, geometry = (feat or {}).get("properties") or {}, (feat or {}).get("geometry") or {}
        no = str(props.get("plot_no") or props.get("plotNo") or props.get("number") or props.get("name") or "").strip()[:20]
        label = f"plot {no}" if no else f"shape {i}"
        kind = KIND_WORDS.get(str(props.get("kind") or props.get("type") or props.get("use") or "").strip().upper().replace(" ", "_"))
        if geometry.get("type") not in ("Polygon", "MultiPolygon") or not geo.valid_shape(geometry):
            problems.append(f"{label} is not a closed shape")
        elif kind is None:
            problems.append(f"{label}: say if it is a plot, road, open space or amenity")
        elif not no and kind == "PLOT":
            problems.append(f"{label} has no plot number")
        else:
            no = no or f"{ {'ROAD': 'R', 'OPEN_SPACE': 'P', 'AMENITY': 'A'}.get(kind, 'U') }{sum(1 for x in out if x['kind'] == kind) + 1}"
            if no.upper() in seen:
                problems.append(f"{label} appears twice")
                continue
            seen.add(no.upper())
            try:
                width = float(props.get("width_m")) if props.get("width_m") not in (None, "") else None
            except (TypeError, ValueError):
                width = None
            out.append({"plotNo": no, "kind": kind, "geometry": {"type": geometry["type"], "coordinates": geometry["coordinates"]}, "areaSqm": round(geo.area_m2(geometry), 2), "widthM": width if width and 0 < width < 200 else None})
    return out, problems


def front_on(plot: dict, roads: Iterable[Tuple[dict, float]]) -> float:
    """How much of a plot's edge lies along a road. Each road comes with how far from its line an edge still counts as on it."""
    roads, best = list(roads), 0.0
    for (ax, ay), (bx, by) in geo._edges(plot):
        middle = ((ax + bx) / 2, (ay + by) / 2)
        if any(geo.distance_from(shape, *middle) <= reach and geo.distance_from(shape, *geo.along([(ax, ay), (bx, by)], 0.15)) <= reach * 1.5 for shape, reach in roads):
            best += geo.distance_m((ax, ay), (bx, by))
    return round(best, 1)


def line(state: str, what: str, what_te: str, text: str, text_te: str, source: Optional[str] = None) -> Dict[str, Any]:
    """One line of a page's checks: ok, fail, warn or info, in both languages."""
    return {"state": state, "what": what, "whatTe": what_te, "text": text, "textTe": text_te, "source": source}


def names_of(numbers: Sequence[str], most: int = 8) -> str:
    return ", ".join(numbers[:most]) + (f" and {len(numbers) - most} more" if len(numbers) > most else "")


def names_te(numbers: Sequence[str], most: int = 8) -> str:
    return ", ".join(numbers[:most]) + (f", మరో {len(numbers) - most}" if len(numbers) > most else "")


def totals(pieces: Sequence[Dict[str, Any]], site_sqm: float) -> Dict[str, float]:
    by = {k: round(sum(p["areaSqm"] for p in pieces if p["kind"] == k), 2) for k in PIECE_NAMES}
    return {**by, "SITE": round(site_sqm, 2), "COUNT": sum(1 for p in pieces if p["kind"] == "PLOT")}


def short_open_space(pieces: Sequence[Dict[str, Any]], site_sqm: float, percent: float) -> float:
    """Sq m of open space the rules ask and the layout does not give."""
    return max(0.0, round(site_sqm * percent / 100 - totals(pieces, site_sqm)["OPEN_SPACE"], 2))


def measure(site: dict, pieces: Sequence[Dict[str, Any]], rules: Dict[str, Any], approach_m: Optional[float], approach_rough: bool, keep_out: Sequence[Tuple[str, dict, float]] = ()) -> List[Dict[str, Any]]:
    """
    A layout against the city's rules. `keep_out`: name, shape and distance of each protected area no plot may stand in. A rule nobody can measure yet, such as
    the width of a road that is not surveyed, is a warning and not a failure.
    """
    land, by = geo.area_m2(site), None
    plots, roads = [p for p in pieces if p["kind"] == "PLOT"], [p for p in pieces if p["kind"] == "ROAD"]
    by, out, rule = totals(pieces, land), [], "Layout rules"

    def say(ok: bool, what: str, what_te: str, text: str, text_te: str, bad: str = "fail") -> None:
        out.append(line("ok" if ok else bad, what, what_te, text, text_te, rule))
    least = float(rules["leastSiteSqm"])
    say(land >= least, "Site", "స్థలం", f"{sqm(land)}; at least {sqm(least)} is needed.", f"{land:,.0f} చ.మీ.; కనీసం {least:,.0f} చ.మీ. ఉండాలి.")
    if approach_m is None:
        out.append(line("warn", "Approach road", "చేరుకునే రోడ్డు", f"The plan has no road here. Measure it on site: it must be {metres(rules['approachRoadM'])} wide.", f"ప్రణాళికలో ఇక్కడ రోడ్డు లేదు. స్థలంలో కొలవండి: {rules['approachRoadM']:g} మీ. ఉండాలి.", rule))
    else:
        say(approach_m >= float(rules["approachRoadM"]) - 0.05, "Approach road", "చేరుకునే రోడ్డు", f"{'About ' if approach_rough else ''}{metres(approach_m)} wide; {metres(rules['approachRoadM'])} is needed.",
            f"వెడల్పు {'సుమారు ' if approach_rough else ''}{approach_m:g} మీ.; {rules['approachRoadM']:g} మీ. కావాలి.", "warn" if approach_rough else "fail")
    for kind, key, name, te in (("OPEN_SPACE", "openSpacePercent", "Open space", "ఖాళీ స్థలం"), ("AMENITY", "amenityPercent", "Site for public use", "ప్రజా అవసరాల స్థలం")):
        need, share = float(rules[key]), by[kind] / land * 100 if land else 0
        short = share < need - 0.05
        extra = " The rest is paid for." if short and kind == "OPEN_SPACE" else ""
        say(not short, name, te, f"{share:.1f}% of the site; {need:g}% is needed.{extra}", f"స్థలంలో {share:.1f}%; {need:g}% ఉండాలి.{' మిగిలిన దానికి ఛార్జీ చెల్లించాలి.' if extra else ''}", "warn" if kind == "OPEN_SPACE" else "fail")
    thin = [r["plotNo"] for r in roads if r["widthM"] is not None and r["widthM"] < float(rules["leastRoadM"]) - 0.05]
    unknown = [r["plotNo"] for r in roads if r["widthM"] is None]
    if not roads:
        out.append(line("fail", "Roads inside", "లోపలి రోడ్లు", "The drawing has no roads.", "డ్రాయింగ్‌లో రోడ్లు లేవు.", rule))
    elif thin or unknown:
        out.append(line("fail" if thin else "warn", "Roads inside", "లోపలి రోడ్లు", f"{names_of(thin)} narrower than {metres(rules['leastRoadM'])}." if thin else f"The drawing does not say how wide {names_of(unknown)} {'is' if len(unknown) == 1 else 'are'}.",
                        f"{names_te(thin)}: {rules['leastRoadM']:g} మీ. కంటే ఇరుకు." if thin else f"{names_te(unknown)} వెడల్పు డ్రాయింగ్‌లో లేదు.", rule))
    else:
        out.append(line("ok", "Roads inside", "లోపలి రోడ్లు", f"All are {metres(rules['leastRoadM'])} wide or more.", f"అన్నీ {rules['leastRoadM']:g} మీ. లేదా అంతకంటే ఎక్కువ.", rule))
    small = [p["plotNo"] for p in plots if p["areaSqm"] < float(rules["leastPlotSqm"]) - 0.5]
    say(bool(plots) and not small, "Plot sizes", "ప్లాట్ల పరిమాణం", f"Plots {names_of(small)} are smaller than {sqm(rules['leastPlotSqm'])}." if small else f"{len(plots)} plots, each {sqm(rules['leastPlotSqm'])} or more." if plots else "The drawing has no plots.",
        f"ప్లాట్లు {names_te(small)}: {rules['leastPlotSqm']:g} చ.మీ. కంటే చిన్నవి." if small else f"{len(plots)} ప్లాట్లు, ఒక్కొక్కటి {rules['leastPlotSqm']:g} చ.మీ. లేదా ఎక్కువ." if plots else "డ్రాయింగ్‌లో ప్లాట్లు లేవు.")
    if roads and plots:
        ways = [(r["geometry"], TOUCH_M) for r in roads]
        fronts = {p["plotNo"]: front_on(p["geometry"], ways) for p in plots}
        shut = [no for no, w in fronts.items() if w < 1]
        narrow = [no for no, w in fronts.items() if 1 <= w < float(rules["leastFrontM"]) - 0.1]
        say(not shut and not narrow, "Way to each plot", "ప్రతి ప్లాటుకు దారి", f"Plots {names_of(shut)} do not touch a road." if shut else f"Plots {names_of(narrow)} have less than {metres(rules['leastFrontM'])} on the road." if narrow else "Every plot opens on a road.",
            f"ప్లాట్లు {names_te(shut)} రోడ్డుకు ఆనుకొని లేవు." if shut else f"ప్లాట్లు {names_te(narrow)}: రోడ్డు వైపు {rules['leastFrontM']:g} మీ. కంటే తక్కువ." if narrow else "ప్రతి ప్లాటుకు రోడ్డు ఉంది.")
    outside = [p["plotNo"] for p in pieces if p["areaSqm"] - geo.overlap_m2(p["geometry"], site) > max(3.0, p["areaSqm"] * 0.03)]
    drawn = sum(p["areaSqm"] for p in pieces)
    if outside:
        out.append(line("fail", "Drawing", "డ్రాయింగ్", f"{names_of(outside)} go past the boundary of the land.", f"{names_te(outside)} స్థలం సరిహద్దు దాటాయి.", None))
    elif drawn > land * 1.02:
        out.append(line("fail", "Drawing", "డ్రాయింగ్", f"The pieces add up to {sqm(drawn)}, more than the site: some lie over each other.", f"భాగాల మొత్తం {drawn:,.0f} చ.మీ., స్థలం కంటే ఎక్కువ: కొన్ని ఒకదానిపై ఒకటి ఉన్నాయి.", None))
    for name, shape, reach in keep_out:
        hit = [p["plotNo"] for p in pieces if p["kind"] in ("PLOT", "AMENITY") and geo.shape_gap_m(p["geometry"], shape) < reach - 0.05]
        if hit:
            out.append(line("fail", name, name, f"Plots {names_of(hit)} lie within {metres(reach)} of it. Leave that part open." if reach else f"Plots {names_of(hit)} lie in it. Leave that part open.", f"ప్లాట్లు {names_te(hit)} ఈ పరిమితిలో ఉన్నాయి. ఆ భాగం ఖాళీగా ఉంచండి.", "Protected areas"))
    return out


def pick_mortgage(plots: Sequence[Dict[str, Any]], percent: float) -> List[str]:
    """The last plots that together make the share held as security."""
    need, out = sum(p["areaSqm"] for p in plots) * percent / 100, []
    for p in reversed(list(plots)):
        if need <= 0.01:
            break
        out.append(p["plotNo"])
        need -= p["areaSqm"]
    return out[::-1]


def may_release(mortgaged: Sequence[Dict[str, Any]], released: Sequence[str], freed_percent: float) -> List[str]:
    """Mortgaged plots that may go back, in order, for the share of works that passed. What stays held is never less than the share of works still to do."""
    whole = sum(p["areaSqm"] for p in mortgaged)
    if freed_percent >= 100:
        return [p["plotNo"] for p in mortgaged if p["plotNo"] not in released]
    may, out = whole * freed_percent / 100 - sum(p["areaSqm"] for p in mortgaged if p["plotNo"] in released), []
    for p in mortgaged:
        if p["plotNo"] not in released and p["areaSqm"] <= may + 0.01:
            out.append(p["plotNo"])
            may -= p["areaSqm"]
    return out

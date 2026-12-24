"""
What a step asks for, once: the console draws the form from it and the server checks the answers by it, so the two cannot drift apart.
The kinds are those of the console's own form (shared/register/ask.ts).
"""
import datetime
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core import geo
from app.core.module_kit import bad_request, today

MOBILE = re.compile(r"^[6-9][0-9]{9}$")
SHAPE_TYPES = {"point": ("Point",), "line": ("LineString",), "area": ("Polygon", "MultiPolygon")}


def ask(key: str, label: str, kind: str = "text", te: Optional[str] = None, **more: Any) -> Dict[str, Any]:
    """`when`: {other answer: value or values} - asked, checked and kept only then."""
    return {"key": key, "label": label, "kind": kind, **({"labelTe": te} if te else {}), **more}


def option(value: str, text: str, te: Optional[str] = None, help: Optional[str] = None) -> Dict[str, Any]:
    return {"value": value, "text": text, **({"textTe": te} if te else {}), **({"help": help} if help else {})}


def options_of(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [option(r["code"], r["name"], r.get("nameTe")) for r in rows]


def settle(fields: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Days written as today or tomorrow, as the day they are when the form is opened or sent."""
    day = today()
    words = {"today": day.isoformat(), "tomorrow": (day + datetime.timedelta(days=1)).isoformat()}
    return [{k: words.get(v, v) if k in ("min", "max", "value") and isinstance(v, str) and f["kind"] == "date" else v for k, v in f.items()} for f in fields]


def _asked(f: Dict[str, Any], values: Dict[str, Any]) -> bool:
    return all((values.get(k) in v if isinstance(v, (list, tuple)) else values.get(k) == v) for k, v in (f.get("when") or {}).items())


def _day(label: str, value: Any) -> datetime.date:
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        raise bad_request(f"{label}: give a day.")


def _place(label: str, lat: Any, lng: Any) -> Tuple[float, float]:
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        raise bad_request(f"{label}: the place is missing. Turn on location or pick it on the map.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise bad_request(f"{label}: this place is not on the map.")
    return lat, lng


def read(fields: Sequence[Dict[str, Any]], values: Dict[str, Any], tenant_id: str) -> Dict[str, Any]:
    """The answers, checked and in their own types. Anything not asked for is dropped."""
    from .uploads import upload_exists
    out: Dict[str, Any] = {}
    for f in settle(fields):
        key, label, kind = f["key"], f["label"], f["kind"]
        if not _asked(f, {**values, **out}):
            continue
        if kind == "proof":
            photo = values.get("photoRef")
            if photo or f.get("photo") != "optional":
                if not upload_exists(tenant_id, photo):
                    raise bad_request("Add a photo taken at the place.")
                out["photoRef"] = photo
            if values.get("latitude") is not None or f.get("place") != "optional":
                out["latitude"], out["longitude"] = _place(label, values.get("latitude"), values.get("longitude"))
            continue
        v = values.get(key)
        if isinstance(v, str):
            v = v.strip()
        if v is None or v == "" or v == []:
            if kind == "tick":
                if not f.get("optional"):
                    raise bad_request(f.get("missing") or f"Tick: {label}.")
                out[key] = False
            elif not f.get("optional"):
                raise bad_request(f.get("missing") or f"{label}: this is needed.")
            else:
                out[key] = None
            continue
        if kind in ("text", "long"):
            v = str(v)
            if len(v) < (f.get("min") or 0):
                raise bad_request(f"{label}: write at least {f['min']} letters.")
            if len(v) > (f.get("max") or (150 if kind == "text" else 3000)):
                raise bad_request(f"{label}: this is too long.")
        elif kind == "mobile":
            if not MOBILE.match(str(v)):
                raise bad_request(f"{label}: give a 10-digit mobile number.")
        elif kind in ("number", "money"):
            try:
                v = Decimal(str(v))
                if not v.is_finite():
                    raise InvalidOperation
            except InvalidOperation:
                raise bad_request(f"{label}: give a number.")
            if f.get("min") is not None and v < Decimal(str(f["min"])):
                raise bad_request(f"{label}: {f['min']} or more.")
            if f.get("max") is not None and v > Decimal(str(f["max"])):
                raise bad_request(f"{label}: {f['max']} or less.")
            v = v.quantize(Decimal("0.01")) if kind == "money" else v
        elif kind == "date":
            v = _day(label, v)
            if f.get("min") and v < _day(label, f["min"]):
                raise bad_request(f"{label}: this day is too early.")
            if f.get("max") and v > _day(label, f["max"]):
                raise bad_request(f"{label}: this day is too late.")
        elif kind in ("select", "choice"):
            if v not in [o["value"] for o in f.get("options") or []]:
                raise bad_request(f"{label}: choose one from the list.")
        elif kind == "many":
            known = [o["value"] for o in f.get("options") or []]
            if not isinstance(v, list) or any(x not in known for x in v):
                raise bad_request(f"{label}: choose from the list.")
            v = list(dict.fromkeys(v))
        elif kind == "tick":
            v = v is True or str(v).lower() == "true"
            if not v and not f.get("optional"):
                raise bad_request(f.get("missing") or f"Tick: {label}.")
        elif kind == "files":
            v = v if isinstance(v, list) else [v]
            if len(v) > 10 or any(not upload_exists(tenant_id, x) for x in v):
                raise bad_request("One of the files did not arrive. Attach it again.")
        elif kind == "mapfile":
            if not isinstance(v, dict) or not isinstance(v.get("features"), list) or not v["features"]:
                raise bad_request(f"{label}: no shapes were found in the file. Save the drawing as GeoJSON.")
            if len(v["features"]) > 2000:
                raise bad_request(f"{label}: up to 2,000 shapes can be read at once.")
        elif kind == "shape":
            want = SHAPE_TYPES.get(f.get("shape") or "area", SHAPE_TYPES["area"])
            if not isinstance(v, dict) or v.get("type") not in want or not geo.valid_shape(v):
                raise bad_request(f"{label}: draw it on the map again.")
            v = {"type": v["type"], "coordinates": v["coordinates"]}
        out[key] = v
    return out

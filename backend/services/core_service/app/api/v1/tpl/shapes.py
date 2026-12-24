"""What is in force on the map on a day: the plan's pieces and the protected areas near a place, and the shapes a screen draws."""
import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import today
from app.db.gis_models import GisGeometry
from app.db.tpl_models import TplArea, TplPlanFeature

Box = Tuple[float, float, float, float]


def on_day(model: Any, day: datetime.date) -> List[Any]:
    return [model.valid_from <= day, or_(model.valid_to.is_(None), model.valid_to > day)]


def in_box(model: Any, box: Box) -> List[Any]:
    return [model.min_lng <= box[2], model.max_lng >= box[0], model.min_lat <= box[3], model.max_lat >= box[1]]


async def pieces_near(db: AsyncSession, tenant_id: str, box: Box, on: Optional[datetime.date] = None, layers: Sequence[str] = ("LANDUSE", "ROAD", "SURVEY"), limit: int = 2000) -> List[TplPlanFeature]:
    F = TplPlanFeature
    return list((await db.execute(select(F).where(F.tenant_id == tenant_id, F.layer.in_(layers), *on_day(F, on or today()), *in_box(F, box)).order_by(F.layer, F.id).limit(limit))).scalars().all())


async def areas_near(db: AsyncSession, tenant_id: str, box: Box, on: Optional[datetime.date] = None, limit: int = 2000) -> List[TplArea]:
    A = TplArea
    return list((await db.execute(select(A).where(A.tenant_id == tenant_id, *on_day(A, on or today()), *in_box(A, box)).order_by(A.area_no).limit(limit))).scalars().all())


def area_facts(a: TplArea) -> Dict[str, Any]:
    """An area as the arithmetic reads it."""
    return {"geometry": a.geometry, "size_ha": a.size_ha, "width_m": a.width_m, "voltage_kv": a.voltage_kv, "grade": a.grade, "own_limit_m": a.own_limit_m}


def piece_facts(f: TplPlanFeature) -> Dict[str, Any]:
    return {"geometry": f.geometry, "kind": f.kind, "name": f.name, "key": f.feature_key, "width_m": f.width_m, "planned_width_m": f.planned_width_m, "notified": f.notified, "is_approximate": f.is_approximate}


def piece_shape(f: TplPlanFeature, **more: Any) -> Dict[str, Any]:
    """A piece for the map: what it is, how it is drawn and what a hover says."""
    return {"id": f.id, "layer": f.layer, "key": f.feature_key, "name": f.name, "kind": f.kind, "widthM": f.width_m, "plannedWidthM": f.planned_width_m, "notified": f.notified, "approximate": f.is_approximate,
            "geometry": f.geometry, **more}


def area_shape(a: TplArea, limit_m: float, name: str, **more: Any) -> Dict[str, Any]:
    """An area for the map, with the outline of its limit around it."""
    ring = geo.buffer(a.geometry, limit_m) if limit_m > 0 else None
    return {"areaNo": a.area_no, "layer": "AREA", "kind": a.kind, "kindName": name, "name": a.name, "approximate": a.is_approximate, "limitM": limit_m, "geometry": a.geometry, "limit": ring, **more}


async def parcel_shape(db: AsyncSession, tenant_id: str, property_id: str) -> Tuple[Optional[Dict[str, Any]], bool]:
    """(a property's outline, whether it is approximate)."""
    g = await db.scalar(select(GisGeometry).where(GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "PARCEL", GisGeometry.ref_id == property_id))
    return (g.geometry, bool(g.is_approximate)) if g else (None, True)


async def parcel_at(db: AsyncSession, tenant_id: str, lng: float, lat: float) -> Optional[GisGeometry]:
    """The land parcel under a point; a surveyed one before an approximate one, a small one before a large one."""
    G = GisGeometry
    rows = (await db.execute(select(G).where(G.tenant_id == tenant_id, G.kind == "PARCEL", G.min_lng <= lng, G.max_lng >= lng, G.min_lat <= lat, G.max_lat >= lat))).scalars().all()
    hits = [g for g in rows if geo.contains(g.geometry or {}, lng, lat)]
    return min(hits, key=lambda g: (g.is_approximate, (g.max_lng - g.min_lng) * (g.max_lat - g.min_lat)), default=None)


def whole_box(shapes: Iterable[Optional[Dict[str, Any]]]) -> Optional[Box]:
    boxes = [geo.shape_bbox(s) for s in shapes if s]
    return geo.merge_bbox(boxes) if boxes else None

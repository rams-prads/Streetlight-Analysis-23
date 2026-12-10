"""
Trades on the map (GIS phase G1, docs/TRL_GIS_PLAN.md): where each trade, application and place that may be trading stands.

One rule decides a position, and every map layer, card and small map uses it:
1. a position someone set: the inspector's phone at a visit, or a pin an officer or the trader dropped;
2. the trade's Property Tax plot (the property's own point, else its parcel's centre);
3. in the demonstration city only, a sample position along the trade's road;
4. the ward's centre.
Positions 3 and 4 are approximate: they are drawn faded and never decide anything on their own.

- GET    /map/place   where one record stands, how that was decided, and whether this user may move it
- PUT    /map/place   move it: a pin dropped on the map, or the phone's position at the place (map.edit)
- DELETE /map/place   forget the pin, so it stands on its property plot again (map.edit)
"""
import datetime
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, not_found, utcnow
from app.db.gis_models import GisGeometry
from app.db.models import Ward
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlApplication, TrlEstablishment, TrlPlace, TrlSuspect
from app.schemas.trl import PlaceIn

from .common import TrlContext, audit, get_setting, person_name, trl_context

router = APIRouter()

KINDS = ("ESTABLISHMENT", "APPLICATION", "SUSPECT")
#: positions a person set, best first; they win over the property plot
SET_SOURCES = ("INSPECTOR_GPS", "OFFICER_PIN", "APPLICANT_PIN")
APPROXIMATE = ("SAMPLE", "WARD_CENTRE")
SOURCE_TEXT = {
    "INSPECTOR_GPS": "Phone position at a visit",
    "OFFICER_PIN": "Pin dropped on the map",
    "APPLICANT_PIN": "Pin dropped on the application",
    "PARCEL": "The property's plot in Property Tax",
    "SAMPLE": "Sample position along the road (demonstration data)",
    "WARD_CENTRE": "Centre of the ward: no better position yet",
}


def _iso(at: Optional[datetime.datetime]) -> Optional[str]:
    """A stored time is UTC; say so, so the browser shows the local date and not the day before."""
    if not at:
        return None
    return at.isoformat() if at.tzinfo else at.isoformat() + "Z"


@dataclass
class Spot:
    lat: float
    lng: float
    source: str
    accuracy_m: Optional[int] = None
    set_by: Optional[str] = None
    set_at: Optional[datetime.datetime] = None

    @property
    def approximate(self) -> bool:
        return self.source in APPROXIMATE

    def as_dict(self) -> Dict:
        return {"lat": round(self.lat, 7), "lng": round(self.lng, 7), "source": self.source, "sourceText": SOURCE_TEXT.get(self.source, self.source),
                "approximate": self.approximate, "accuracyM": self.accuracy_m, "setBy": self.set_by,
                "setAt": _iso(self.set_at)}


#: one record to place: (id, Property Tax property id, property UPIN, ward id)
Ref = Tuple[str, Optional[str], Optional[str], Optional[str]]


async def ward_shapes(db: AsyncSession, tenant_id: str) -> Dict[str, dict]:
    rows = (await db.execute(select(GisGeometry.ref_id, GisGeometry.geometry).where(GisGeometry.tenant_id == tenant_id,
                                                                                    GisGeometry.kind == "WARD"))).all()
    return {ref: g for ref, g in rows if g}


async def resolve(db: AsyncSession, tenant_id: str, kind: str, refs: Iterable[Ref]) -> Dict[str, Spot]:
    """The best position of each record, by the rule at the top of this file. Records with no ward shape and nothing better are left out."""
    refs = list(refs)
    if not refs:
        return {}
    ids = [r[0] for r in refs]
    stmt = select(TrlPlace).where(TrlPlace.tenant_id == tenant_id, TrlPlace.ref_kind == kind)
    if len(ids) <= 500:
        stmt = stmt.where(TrlPlace.ref_id.in_(ids))
    placed = {p.ref_id: p for p in (await db.execute(stmt)).scalars().all()}

    prop_ids = {r[1] for r in refs if r[1]}
    upins = {r[2] for r in refs if r[2] and not r[1]}
    props: Dict[str, PtxProperty] = {}
    if prop_ids or upins:
        conds = []
        if prop_ids:
            conds.append(PtxProperty.id.in_(list(prop_ids)))
        if upins:
            conds.append(PtxProperty.upin.in_(list(upins)))
        for p in (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == tenant_id, or_(*conds)))).scalars().all():
            props[p.id] = p
            props[p.upin] = p
    parcels = {}
    if props:
        parcels = dict((await db.execute(select(GisGeometry.ref_id, GisGeometry.geometry).where(
            GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "PARCEL",
            GisGeometry.ref_id.in_(list({p.id for p in props.values()}))))).all())
    centres = {w: geo.centroid(g) for w, g in (await ward_shapes(db, tenant_id)).items()}

    out: Dict[str, Spot] = {}
    for rid, prop_id, upin, ward_id in refs:
        row = placed.get(rid)
        if row is not None and row.source in SET_SOURCES:
            out[rid] = Spot(row.latitude, row.longitude, row.source, row.accuracy_m, row.set_by, row.set_at)
            continue
        prop = props.get(prop_id) if prop_id else props.get(upin) if upin else None
        if prop is not None:
            if prop.latitude is not None and prop.longitude is not None and not prop.location_pending:
                out[rid] = Spot(prop.latitude, prop.longitude, "PARCEL")
                continue
            c = geo.centroid(parcels[prop.id]) if prop.id in parcels else None
            if c:
                out[rid] = Spot(c[1], c[0], "PARCEL")
                continue
        if row is not None:
            out[rid] = Spot(row.latitude, row.longitude, row.source, row.accuracy_m, row.set_by, row.set_at)
            continue
        c = centres.get(ward_id) if ward_id else None
        if c:
            out[rid] = Spot(c[1], c[0], "WARD_CENTRE")
    return out


def est_ref(e: TrlEstablishment) -> Ref:
    return (e.id, e.ptx_property_id, e.property_upin, e.ward_id)


def app_ref(a: TrlApplication) -> Ref:
    return (a.id, a.ptx_property_id, a.property_upin, a.ward_id)


def suspect_ref(s: TrlSuspect) -> Ref:
    return (s.id, None, s.property_upin, s.ward_id)


async def place_of(db: AsyncSession, tenant_id: str, kind: str, ref: Ref) -> Optional[Spot]:
    """The position of one record, by the same rule (used by the record screens' small maps)."""
    if kind == "APPLICATION":
        # an application for a licence already issued stands where its trade stands
        app = await db.get(TrlApplication, ref[0])
        if app is not None and app.establishment_id:
            est = await db.get(TrlEstablishment, app.establishment_id)
            if est is not None:
                return (await resolve(db, tenant_id, "ESTABLISHMENT", [est_ref(est)])).get(est.id)
    return (await resolve(db, tenant_id, kind, [ref])).get(ref[0])


# ------------------------------------------------------------------------------------------------
# The record screens' small map
# ------------------------------------------------------------------------------------------------

async def _record(db: AsyncSession, tenant_id: str, kind: str, ref: str):
    """The record by its number (licence, application or place reference) or id, with what is needed to place it."""
    kind = (kind or "").upper()
    if kind == "ESTABLISHMENT":
        row = await db.scalar(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id,
                                                             or_(TrlEstablishment.licence_no == ref, TrlEstablishment.id == ref)))
        return kind, row, (est_ref(row) if row else None), (row.licence_no if row else None)
    if kind == "APPLICATION":
        row = await db.scalar(select(TrlApplication).where(TrlApplication.tenant_id == tenant_id,
                                                           or_(TrlApplication.application_no == ref, TrlApplication.id == ref)))
        return kind, row, (app_ref(row) if row else None), (row.application_no if row else None)
    if kind == "SUSPECT":
        row = await db.scalar(select(TrlSuspect).where(TrlSuspect.tenant_id == tenant_id, or_(TrlSuspect.ref_no == ref, TrlSuspect.id == ref)))
        return kind, row, (suspect_ref(row) if row else None), (row.ref_no if row else None)
    raise bad_request("Choose what to place: a licence, an application or a place that may be trading.")


async def _answer(db: AsyncSession, ctx: TrlContext, kind: str, row, ref: Ref, number: str) -> Dict:
    spot = await place_of(db, ctx.tenant_id, kind, ref)
    ward = await db.scalar(select(Ward).where(Ward.tenant_id == ctx.tenant_id, Ward.id == ref[3])) if ref[3] else None
    shape = (await ward_shapes(db, ctx.tenant_id)).get(ref[3]) if ref[3] else None
    out = spot.as_dict() if spot else None
    if out and out.get("setBy"):
        out["setBy"] = await person_name(db, out["setBy"])
    return {"kind": kind, "ref": number, "place": out, "upin": ref[2],
            "ward": {"wardId": ward.id, "wardNumber": ward.ward_number, "wardName": ward.ward_name,
                     "bbox": list(geo.bbox(shape)) if shape else None} if ward else None,
            "canMove": ctx.can("map.edit"), "canForget": ctx.can("map.edit") and bool(ref[2] and out and out["source"] in SET_SOURCES)}


@router.get("/map/place")
async def get_place(kind: str = Query(...), ref: str = Query(..., min_length=1, max_length=40),
                    ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("map.view")
    kind, row, r, number = await _record(db, ctx.tenant_id, kind, ref)
    if row is None:
        raise not_found("There is no such record in this city.")
    return await _answer(db, ctx, kind, row, r, number)


async def _inside_city(db: AsyncSession, tenant_id: str, lng: float, lat: float) -> bool:
    shapes = list((await ward_shapes(db, tenant_id)).values())
    if not shapes:
        return True  # the city has no outlines yet: nothing to check against
    if any(geo.contains(g, lng, lat) for g in shapes):
        return True
    box = geo.merge_bbox(geo.bbox(g) for g in shapes)
    margin = float((await get_setting(db, tenant_id, "map")).get("outsideCityM") or 0)
    dx, dy = margin / geo.m_per_deg_lng(lat), margin / geo.M_PER_DEG_LAT
    return box is not None and box[0] - dx <= lng <= box[2] + dx and box[1] - dy <= lat <= box[3] + dy


async def save_place(db: AsyncSession, ctx: TrlContext, kind: str, ref_id: str, number: str, lat: float, lng: float, source: str,
                     accuracy_m: Optional[int]) -> None:
    """Sets where a record stands, and keeps where it stood before in the audit log."""
    old = await db.scalar(select(TrlPlace).where(TrlPlace.tenant_id == ctx.tenant_id, TrlPlace.ref_kind == kind, TrlPlace.ref_id == ref_id))
    before = {"lat": old.latitude, "lng": old.longitude, "source": old.source} if old else None
    if old is None:
        old = TrlPlace(tenant_id=ctx.tenant_id, ref_kind=kind, ref_id=ref_id)
        db.add(old)
    old.latitude, old.longitude, old.source = lat, lng, source
    old.accuracy_m, old.set_by, old.set_at = accuracy_m, ctx.username, utcnow()
    audit(db, ctx, "PLACE_SET", kind, ref_id, before, {"ref": number, "lat": lat, "lng": lng, "source": source, "accuracyM": accuracy_m})


@router.put("/map/place")
async def set_place(body: PlaceIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("map.edit")
    kind, row, r, number = await _record(db, ctx.tenant_id, body.kind, body.ref)
    if row is None:
        raise not_found("There is no such record in this city.")
    if not await _inside_city(db, ctx.tenant_id, body.lng, body.lat):
        raise bad_request("That point is outside the city. Move the pin onto the trade's premises.")
    source = "INSPECTOR_GPS" if (body.how or "").upper() == "GPS" else "OFFICER_PIN"
    await save_place(db, ctx, kind, r[0], number, body.lat, body.lng, source, body.accuracy_m)
    await db.commit()
    return await _answer(db, ctx, kind, row, r, number)


@router.delete("/map/place")
async def forget_place(kind: str = Query(...), ref: str = Query(..., min_length=1, max_length=40),
                       ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("map.edit")
    kind, row, r, number = await _record(db, ctx.tenant_id, kind, ref)
    if row is None:
        raise not_found("There is no such record in this city.")
    old = await db.scalar(select(TrlPlace).where(TrlPlace.tenant_id == ctx.tenant_id, TrlPlace.ref_kind == kind, TrlPlace.ref_id == r[0],
                                                 TrlPlace.source.in_(SET_SOURCES)))
    if old is not None:
        audit(db, ctx, "PLACE_FORGOTTEN", kind, r[0], {"lat": old.latitude, "lng": old.longitude, "source": old.source}, None)
        await db.delete(old)
        await db.commit()
    return await _answer(db, ctx, kind, row, r, number)

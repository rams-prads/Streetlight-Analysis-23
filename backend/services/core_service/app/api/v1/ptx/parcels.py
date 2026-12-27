"""
Permanent numbers for land, buildings and units (SRS PTX-FR-001), splitting and joining plots on the map (PTX-FR-018), and apartment
buildings taxed in the builder's name until each flat is sold (PTX-FR-009).
"""
import re
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.ptx_calc import money
from app.db.gis_models import GisGeometry
from app.db.ptx_models import PtxProperty, utcnow
from app.db.ptx_parcel_models import PtxBuilderProject, PtxBuilderUnit, PtxBuilding, PtxOldNumber, PtxParcel, PtxSegment, PtxUnitId
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx_parcels import BuilderProjectIn, MergePreview, SplitPreview, StateNumberIn, UlpinIn, UnitSaleIn
from .common import (
    PtxAPIRoute, PtxContext, audit, bad_request, conflict, emit_event, get_setting, load_property, new_doc_no, not_found, page, paginate, ptx_context,
    today, ward_maps,
)

router = APIRouter(route_class=PtxAPIRoute)
SQM_PER_SQYD = 0.83612736


# ------------------------------------------------------------------------------------------------
# Numbers
# ------------------------------------------------------------------------------------------------

def unit_code(parcel_no: str, building_no: Optional[int], unit_no: Optional[int]) -> str:
    return parcel_no if building_no is None else f"{parcel_no}-B{building_no:02d}-U{unit_no:04d}"


async def ensure_ids(db: AsyncSession, actor: str, prop: PtxProperty) -> PtxUnitId:
    """The property's parcel, building and unit; made on first use. Flats of one apartment building share its parcel and building."""
    unit = await db.scalar(select(PtxUnitId).where(PtxUnitId.property_id == prop.id))
    if unit is not None:
        return unit
    parcel = building = None
    if prop.complex_name:
        near = (await db.execute(select(PtxBuilding, PtxParcel).join(PtxParcel, PtxParcel.id == PtxBuilding.parcel_id).where(
            PtxBuilding.tenant_id == prop.tenant_id, PtxBuilding.name == prop.complex_name, PtxParcel.ward_id == prop.ward_id,
            PtxParcel.status == "ACTIVE").limit(1))).first()
        if near:
            building, parcel = near
    if parcel is None:
        parcel = PtxParcel(tenant_id=prop.tenant_id, parcel_no=await new_doc_no(db, prop.tenant_id, "TPN", "parcel"), is_provisional=True,
                           ward_id=prop.ward_id, created_by=actor)
        db.add(parcel)
        await db.flush()
    if building is None and prop.property_type != "VACANT_LAND":
        building = await _new_building(db, parcel, prop.complex_name)
    return await _place(db, prop, parcel, building)


async def _new_building(db: AsyncSession, parcel: PtxParcel, name: Optional[str]) -> PtxBuilding:
    last = await db.scalar(select(func.max(PtxBuilding.building_no)).where(PtxBuilding.parcel_id == parcel.id))
    building = PtxBuilding(tenant_id=parcel.tenant_id, parcel_id=parcel.id, building_no=(last or 0) + 1, name=name)
    db.add(building)
    await db.flush()
    return building


async def _place(db: AsyncSession, prop: PtxProperty, parcel: PtxParcel, building: Optional[PtxBuilding]) -> PtxUnitId:
    number = None
    if building is not None:
        number = (await db.scalar(select(func.max(PtxUnitId.unit_no)).where(PtxUnitId.building_id == building.id)) or 0) + 1  # closed units count too
    unit = PtxUnitId(tenant_id=prop.tenant_id, property_id=prop.id, parcel_id=parcel.id, building_id=building.id if building else None, unit_no=number,
                     code=unit_code(parcel.parcel_no, building.building_no if building else None, number),
                     land_share_sqyd=prop.site_area_sqyd if prop.complex_name else None)
    db.add(unit)
    await db.flush()
    return unit


async def built_on(db: AsyncSession, prop: PtxProperty) -> None:
    """A vacant plot got a building: the same parcel now has a building and a unit."""
    unit = await db.scalar(select(PtxUnitId).where(PtxUnitId.property_id == prop.id))
    if unit is None or unit.building_id is not None or prop.property_type == "VACANT_LAND":
        return
    parcel = await db.get(PtxParcel, unit.parcel_id)
    building = await _new_building(db, parcel, prop.complex_name)
    unit.building_id, unit.unit_no = building.id, 1
    unit.code = unit_code(parcel.parcel_no, building.building_no, 1)


async def close_ids(db: AsyncSession, prop: PtxProperty) -> None:
    """The parcel is closed when nothing active is left on it. A demolished building leaves its land."""
    unit = await db.scalar(select(PtxUnitId).where(PtxUnitId.property_id == prop.id))
    if unit is None or prop.retired_reason == "DEMOLISHED":
        return
    await db.flush()
    left = await db.scalar(select(func.count(PtxUnitId.id)).join(PtxProperty, PtxProperty.id == PtxUnitId.property_id).where(
        PtxUnitId.parcel_id == unit.parcel_id, PtxProperty.status == "ACTIVE", PtxProperty.id != prop.id))
    if not left:
        (await db.get(PtxParcel, unit.parcel_id)).status = "RETIRED"


async def identity_of(db: AsyncSession, prop: PtxProperty) -> Optional[Dict]:
    row = (await db.execute(select(PtxUnitId, PtxParcel, PtxBuilding).join(PtxParcel, PtxParcel.id == PtxUnitId.parcel_id).outerjoin(
        PtxBuilding, PtxBuilding.id == PtxUnitId.building_id).where(PtxUnitId.property_id == prop.id))).first()
    if row is None:
        return None
    unit, parcel, building = row
    numbers = (await db.execute(select(PtxOldNumber).where(PtxOldNumber.property_id == prop.id).order_by(PtxOldNumber.recorded_at))).scalars().all()
    return {"unitCode": unit.code, "parcelNo": parcel.parcel_no, "provisional": parcel.is_provisional, "parcelStatus": parcel.status,
            "buildingName": building.name if building else None, "stateNumber": prop.state_ref, "oldAssessmentNo": prop.old_assessment_no,
            "landShareSqyd": float(unit.land_share_sqyd) if unit.land_share_sqyd is not None else None, "landSharePercent": unit.land_share_percent,
            "earlierNumbers": [{"kind": n.kind, "number": n.number, "note": n.note} for n in numbers]}


def numbers_like(tenant_id: str, like: str):
    """Property ids whose unit code or any earlier number contains the text, for the search box."""
    return or_(PtxProperty.id.in_(select(PtxUnitId.property_id).where(PtxUnitId.tenant_id == tenant_id, PtxUnitId.code.ilike(like))),
               PtxProperty.id.in_(select(PtxOldNumber.property_id).where(PtxOldNumber.tenant_id == tenant_id, PtxOldNumber.number.ilike(like))),
               PtxProperty.state_ref.ilike(like))


@router.get("/parcels")
async def list_parcels(search: Optional[str] = Query(None), provisional: Optional[bool] = Query(None), status: Optional[str] = Query(None),
                       ward_id: Optional[str] = Query(None, alias="wardId"), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("property.view")
    stmt = select(PtxParcel).where(PtxParcel.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxParcel.ward_id))
    if provisional is not None:
        stmt = stmt.where(PtxParcel.is_provisional.is_(provisional))
    if status:
        stmt = stmt.where(PtxParcel.status == status.upper())
    if ward_id:
        stmt = stmt.where(PtxParcel.ward_id == ward_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxParcel.parcel_no.ilike(like), PtxParcel.id.in_(select(PtxUnitId.parcel_id).join(
            PtxProperty, PtxProperty.id == PtxUnitId.property_id).where(PtxUnitId.tenant_id == ctx.tenant_id, or_(
                PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like), PtxProperty.complex_name.ilike(like), numbers_like(ctx.tenant_id, like))))))
    rows, total = await paginate(db, stmt.order_by(PtxParcel.status, PtxParcel.parcel_no), skip, limit)
    parcels = [p for (p,) in rows]
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([{**p, "units": units} for p, units in zip([_parcel_dict(p, wards) for p in parcels], await _units_of(db, [p.id for p in parcels]))], total, skip, limit)


def _parcel_dict(p: PtxParcel, wards: Dict) -> Dict:
    w = wards.get(p.ward_id, {})
    return {"parcelNo": p.parcel_no, "provisional": p.is_provisional, "status": p.status, "wardNumber": w.get("wardNumber"), "wardName": w.get("wardName"),
            "createdAt": p.created_at, "ulpinSetBy": p.ulpin_set_by, "ulpinSetAt": p.ulpin_set_at, "ulpinSource": p.ulpin_source}


async def _units_of(db: AsyncSession, parcel_ids: List[str]) -> List[List[Dict]]:
    found: Dict[str, List[Dict]] = {i: [] for i in parcel_ids}
    for unit, prop in (await db.execute(select(PtxUnitId, PtxProperty).join(PtxProperty, PtxProperty.id == PtxUnitId.property_id).where(
            PtxUnitId.parcel_id.in_(parcel_ids or ["__none__"])).order_by(PtxUnitId.code))).all():
        found[unit.parcel_id].append({"unitCode": unit.code, "upin": prop.upin, "stateNumber": prop.state_ref, "oldAssessmentNo": prop.old_assessment_no,
                                      "address": prop.address, "status": prop.status, "complexName": prop.complex_name, "unitNo": prop.unit_no,
                                      "landShareSqyd": float(unit.land_share_sqyd) if unit.land_share_sqyd is not None else None})
    return [found[i] for i in parcel_ids]


@router.post("/parcels/{parcel_no}/ulpin")
async def set_ulpin(parcel_no: str, payload: UlpinIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """The survey department issued the parcel's ULPIN: it replaces the provisional number, which stays searchable."""
    ctx.require("property.edit")
    parcel = await db.scalar(select(PtxParcel).where(PtxParcel.tenant_id == ctx.tenant_id, PtxParcel.parcel_no == parcel_no).with_for_update())
    if parcel is None:
        raise not_found(f"Parcel {parcel_no} not found.")
    ctx.ensure_scope(parcel.ward_id)
    if not parcel.is_provisional:
        raise bad_request("This parcel already has its ULPIN. An ULPIN is permanent.")
    ulpin = payload.ulpin.strip().upper()
    if await db.scalar(select(PtxParcel.id).where(PtxParcel.tenant_id == ctx.tenant_id, PtxParcel.parcel_no == ulpin)):
        raise conflict(f"ULPIN {ulpin} already belongs to another parcel.")
    old = parcel.parcel_no
    parcel.parcel_no, parcel.is_provisional = ulpin, False
    parcel.ulpin_set_by, parcel.ulpin_set_at, parcel.ulpin_source = ctx.username, utcnow(), payload.source.strip()
    for unit, building in (await db.execute(select(PtxUnitId, PtxBuilding).outerjoin(PtxBuilding, PtxBuilding.id == PtxUnitId.building_id).where(
            PtxUnitId.parcel_id == parcel.id))).all():
        db.add(PtxOldNumber(tenant_id=ctx.tenant_id, property_id=unit.property_id, kind="PROVISIONAL", number=unit.code, note="Before the ULPIN was issued",
                            recorded_by=ctx.username))
        unit.code = unit_code(ulpin, building.building_no if building else None, unit.unit_no)
    audit(db, ctx, "ULPIN_SET", "parcel", parcel.id, {"parcelNo": old}, {"parcelNo": ulpin, "source": payload.source})
    await db.commit()
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return {**_parcel_dict(parcel, wards), "units": (await _units_of(db, [parcel.id]))[0]}


@router.post("/parcels/backfill")
async def give_numbers(ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Gives every property that has none yet its parcel, building and unit number. Safe to run again."""
    ctx.require("property.edit")
    made = await number_missing(db, ctx.username, ctx.tenant_id)
    audit(db, ctx, "PARCEL_NUMBERS_GIVEN", "parcel", None, None, {"properties": made})
    await db.commit()
    return {"numbered": made}


async def number_missing(db: AsyncSession, actor: str, tenant_id: str) -> int:
    props = (await db.execute(select(PtxProperty).outerjoin(PtxUnitId, PtxUnitId.property_id == PtxProperty.id).where(
        PtxProperty.tenant_id == tenant_id, PtxUnitId.id.is_(None)).order_by(PtxProperty.created_at, PtxProperty.upin))).scalars().all()
    for prop in props:
        await ensure_ids(db, actor, prop)
        if prop.status != "ACTIVE":
            await close_ids(db, prop)
    return len(props)


@router.post("/properties/{upin}/state-number")
async def set_state_number(upin: str, payload: StateNumberIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """The number the state platform knows the property by (in Telangana the 10-digit PTIN)."""
    from .assess import record_change
    ctx.require("property.edit")
    prop = await load_property(db, ctx, upin=upin, for_update=True)
    ctx.ensure_scope(prop.ward_id)
    number = payload.number.strip().upper()
    rule = await get_setting(db, ctx.tenant_id, "propertyNumbers")
    if not re.fullmatch(rule.get("stateNumberPattern") or r".+", number):
        raise bad_request(f"{rule.get('stateNumberName') or 'The state number'} must be {rule.get('stateNumberHint') or 'in the notified format'}.")
    if await db.scalar(select(PtxProperty.id).where(PtxProperty.tenant_id == ctx.tenant_id, PtxProperty.state_ref == number, PtxProperty.id != prop.id)) or await db.scalar(
            select(PtxOldNumber.id).where(PtxOldNumber.tenant_id == ctx.tenant_id, PtxOldNumber.kind == "STATE", PtxOldNumber.number == number, PtxOldNumber.property_id != prop.id)):
        raise conflict(f"{number} belongs, or belonged, to another property.")
    if prop.state_ref and prop.state_ref != number:
        db.add(PtxOldNumber(tenant_id=ctx.tenant_id, property_id=prop.id, kind="STATE", number=prop.state_ref, note=payload.reason[:200], recorded_by=ctx.username))
    record_change(db, ctx.username, prop, "state_ref", number, payload.reason)
    await ensure_ids(db, ctx.username, prop)
    audit(db, ctx, "STATE_NUMBER_SET", "property", prop.id, None, {"upin": prop.upin, "number": number})
    await db.commit()
    return await identity_of(db, prop)


# ------------------------------------------------------------------------------------------------
# Splitting and joining plots on the map
# ------------------------------------------------------------------------------------------------

async def outline_of(db: AsyncSession, tenant_id: str, property_id: str) -> Optional[GisGeometry]:
    return await db.scalar(select(GisGeometry).where(GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "PARCEL", GisGeometry.ref_id == property_id))


async def keep_outline(db: AsyncSession, actor: str, prop: PtxProperty, shape: Dict) -> None:
    """The outline an officer drew becomes the plot of the new property."""
    if not geo.valid_polygon(shape):
        raise bad_request("The outline of the plot is not a closed shape.")
    box, centre = geo.bbox(shape), geo.centroid(shape)
    db.add(GisGeometry(tenant_id=prop.tenant_id, kind="PARCEL", ref_id=prop.id, geometry=shape, min_lng=box[0], min_lat=box[1], max_lng=box[2],
                       max_lat=box[3], source="OFFICER_DRAWN", is_approximate=False, updated_by=actor))
    if centre and geo.contains(shape, *centre):
        prop.longitude, prop.latitude, prop.location_pending = round(centre[0], 7), round(centre[1], 7), False


def _sqyd(shape: Dict) -> float:
    return round(geo.area_m2(shape) / SQM_PER_SQYD, 2)


@router.post("/parcels/split-preview")
async def preview_split(payload: SplitPreview, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    """Cuts the plot along the lines drawn on the map. Each part gets its share of the area on record, so the parts always add up."""
    ctx.require("case.create")
    prop = await load_property(db, ctx, upin=payload.upin)
    row = await outline_of(db, ctx.tenant_id, prop.id)
    if row is None:
        raise bad_request("This property has no plot outline on the map yet. Enter the parts by their area instead.")
    pieces = [row.geometry]
    for n, line in enumerate(payload.lines, start=1):
        middle = ((line.start[0] + line.end[0]) / 2, (line.start[1] + line.end[1]) / 2)
        hit = next((i for i, p in enumerate(pieces) if geo.contains(p, *middle)), None)
        cut = geo.split_polygon(pieces[hit], tuple(line.start), tuple(line.end)) if hit is not None else []
        if not cut:
            raise bad_request(f"Line {n} does not cross the plot. Draw it from one side of the plot to the other.")
        pieces[hit:hit + 1] = cut
    drawn = [_sqyd(p) for p in pieces]
    record = float(prop.site_area_sqyd or 0) or sum(drawn)
    areas = [float(money(record * d / sum(drawn))) for d in drawn]
    areas[-1] = round(record - sum(areas[:-1]), 2)
    return {"upin": prop.upin, "recordAreaSqyd": record, "drawnAreaSqyd": round(sum(drawn), 2), "approximate": row.is_approximate, "outline": row.geometry,
            "parts": [{"outline": p, "areaSqyd": a, "drawnSqyd": d} for p, a, d in zip(pieces, areas, drawn)]}


@router.post("/parcels/merge-preview")
async def preview_merge(payload: MergePreview, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.create")
    shapes, area, missing = [], Decimal("0"), []
    for upin in dict.fromkeys(u.strip().upper() for u in payload.upins):
        prop = await load_property(db, ctx, upin=upin)
        row = await outline_of(db, ctx.tenant_id, prop.id)
        area += Decimal(str(prop.site_area_sqyd or 0))
        (shapes.append(row) if row is not None else missing.append(prop.upin))
    if missing:
        return {"outline": None, "touching": False, "areaSqyd": float(area), "approximate": False, "missing": missing}
    joined, touching = geo.join_polygons([r.geometry for r in shapes])
    return {"outline": joined, "touching": touching, "areaSqyd": float(area), "approximate": any(r.is_approximate for r in shapes), "missing": []}


# ------------------------------------------------------------------------------------------------
# Builder projects
# ------------------------------------------------------------------------------------------------

def shares(areas: List[Decimal], rule: str) -> List[Decimal]:
    """Each unit's share of the common areas and of the land: by its own area, or the same for all."""
    if rule == "EQUAL":
        return [Decimal(1) / len(areas)] * len(areas)
    total = sum(areas, Decimal("0"))
    return [a / total for a in areas]


def divide(total: Decimal, parts: List[Decimal]) -> List[Decimal]:
    """Splits an amount to two decimals so that the pieces add up exactly."""
    out = [money(total * p) for p in parts]
    out[-1] = money(out[-1] + total - sum(out, Decimal("0")))
    return out


async def project_dict(db: AsyncSession, p: PtxBuilderProject, wards: Dict, full: bool = False) -> Dict:
    prop = await db.get(PtxProperty, p.property_id)
    units = (await db.execute(select(PtxBuilderUnit).where(PtxBuilderUnit.project_id == p.id).order_by(PtxBuilderUnit.floor_no, PtxBuilderUnit.unit_no))).scalars().all()
    out = {"projectNo": p.project_no, "name": p.name, "upin": prop.upin, "address": prop.address, "wardNumber": wards.get(p.ward_id, {}).get("wardNumber"),
           "shareRule": p.share_rule, "landSqyd": float(p.land_sqyd), "commonSqft": float(p.common_sqft), "status": p.status, "createdAt": p.created_at,
           "units": len(units), "sold": sum(u.status == "SOLD" for u in units)}
    if full:
        upins = dict((await db.execute(select(PtxProperty.id, PtxProperty.upin).where(PtxProperty.id.in_([u.property_id for u in units if u.property_id] or ["__none__"])))).all())
        out["unitList"] = [{"unitNo": u.unit_no, "floorNo": u.floor_no, "usageCode": u.usage_code, "constructionCode": u.construction_code, "builtupSqft": float(u.builtup_sqft),
                            "commonShareSqft": float(u.common_share_sqft), "landShareSqyd": float(u.land_share_sqyd), "sharePercent": u.share_percent, "status": u.status,
                            "upin": upins.get(u.property_id), "deedNo": u.deed_no, "deedDate": u.deed_date} for u in units]
    return out


def _unsold_floors(units: List[PtxBuilderUnit]) -> List[Dict]:
    """The builder's own floors: every unsold flat's area by floor and use, with their share of the common areas."""
    rows: Dict = {}
    for u in units:
        for portion, area in (("FULL", u.builtup_sqft), ("COMMON", u.common_share_sqft)):
            if area and area > 0:
                key = (u.floor_no, portion, u.usage_code, u.construction_code)
                rows[key] = rows.get(key, Decimal("0")) + Decimal(str(area))
    return [{"floorNo": f, "portion": portion, "usageCode": use, "constructionCode": c, "builtupSqft": float(area), "occupancy": "OWNER"}
            for (f, portion, use, c), area in sorted(rows.items())]


@router.get("/builder-projects")
async def list_projects(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    stmt = select(PtxBuilderProject).join(PtxProperty, PtxProperty.id == PtxBuilderProject.property_id).where(
        PtxBuilderProject.tenant_id == ctx.tenant_id, ctx.ward_filter(PtxBuilderProject.ward_id))
    if status:
        stmt = stmt.where(PtxBuilderProject.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxBuilderProject.project_no.ilike(like), PtxBuilderProject.name.ilike(like), PtxProperty.upin.ilike(like), PtxProperty.address.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxBuilderProject.status.desc(), PtxBuilderProject.created_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([await project_dict(db, p, wards) for (p,) in rows], total, skip, limit)


async def _project(db: AsyncSession, ctx: PtxContext, number: str, lock: bool = False) -> PtxBuilderProject:
    stmt = select(PtxBuilderProject).where(PtxBuilderProject.tenant_id == ctx.tenant_id, PtxBuilderProject.project_no == number)
    p = await db.scalar(stmt.with_for_update() if lock else stmt)
    if p is None:
        raise not_found(f"Builder project {number} not found.")
    ctx.ensure_scope(p.ward_id)
    return p


@router.get("/builder-projects/{number}")
async def get_project(number: str, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    p = await _project(db, ctx, number)
    return await project_dict(db, p, (await ward_maps(db, ctx.tenant_id))[0], full=True)


@router.post("/builder-projects", status_code=201)
async def start_project(payload: BuilderProjectIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """The builder's property is charged on every unsold flat, from the unit list, until each is sold."""
    from .assess import set_floors, validate_details, effective_period_start, property_details
    from .revise import reassess_now
    ctx.require("builder.manage")
    prop = await load_property(db, ctx, upin=payload.upin, for_update=True)
    ctx.ensure_scope(prop.ward_id)
    if prop.status != "ACTIVE" or prop.property_type == "VACANT_LAND":
        raise bad_request("Choose an active property with a building on it.")
    if not prop.site_area_sqyd:
        raise bad_request("Record the area of the land first; every flat gets a share of it.")
    from app.api.v1.bpm import rera_stop
    stop = await rera_stop(db, ctx.tenant_id, prop.building_permission_no)
    if stop:
        raise conflict(stop)
    if await db.scalar(select(PtxBuilderProject.id).where(PtxBuilderProject.property_id == prop.id)):
        raise conflict("This property is already a builder project.")
    if await db.scalar(select(PtxSegment.id).where(PtxSegment.property_id == prop.id, PtxSegment.status == "ACTIVE")):
        raise bad_request("End the part-uses on this property first; its floors will follow the list of flats.")
    names = [u.unit_no.strip().upper() for u in payload.units]
    if len(set(names)) != len(names):
        raise bad_request("Each unit number can appear only once.")
    rule = payload.share_rule or (await get_setting(db, ctx.tenant_id, "apartment")).get("shareRule", "BY_AREA")
    parts = shares([Decimal(str(u.builtup_sqft)) for u in payload.units], rule)
    p = PtxBuilderProject(tenant_id=ctx.tenant_id, project_no=await new_doc_no(db, ctx.tenant_id, "PBP", "builder"), property_id=prop.id, ward_id=prop.ward_id,
                          name=payload.name.strip(), share_rule=rule, land_sqyd=prop.site_area_sqyd, common_sqft=Decimal(str(payload.common_area_sqft)), created_by=ctx.username)
    db.add(p)
    await db.flush()
    common, land = divide(p.common_sqft, parts), divide(Decimal(str(prop.site_area_sqyd)), parts)
    units = [PtxBuilderUnit(tenant_id=ctx.tenant_id, project_id=p.id, unit_no=n, floor_no=u.floor_no, usage_code=u.usage_code, construction_code=u.construction_code,
                            builtup_sqft=Decimal(str(u.builtup_sqft)), common_share_sqft=c, land_share_sqyd=a, share_percent=round(float(s) * 100, 3))
             for n, u, s, c, a in zip(names, payload.units, parts, common, land)]
    db.add_all(units)
    floors = _unsold_floors(units)
    await validate_details(db, ctx, property_details(prop), floors)
    start = await effective_period_start(db, ctx.tenant_id, today())
    await set_floors(db, ctx.username, prop, floors, start, f"Builder project {p.project_no}")
    if not prop.complex_name:
        prop.complex_name = p.name
    building_id = (await ensure_ids(db, ctx.username, prop)).building_id
    (await db.get(PtxBuilding, building_id)).name = prop.complex_name  # flats sold later join this building
    await db.flush()
    await reassess_now(db, ctx, prop, "BUILDER", start, "Builder project", f"{p.name}: {len(units)} flats taxed in the builder's name until sold")
    audit(db, ctx, "BUILDER_PROJECT_STARTED", "property", prop.id, None, {"projectNo": p.project_no, "units": len(units), "shareRule": rule})
    await db.commit()
    return await project_dict(db, p, (await ward_maps(db, ctx.tenant_id))[0], full=True)


async def sell_unit(db: AsyncSession, ctx: PtxContext, p: PtxBuilderProject, unit_no: str, sale: UnitSaleIn) -> PtxProperty:
    """A sale deed arrived: the flat gets its own number, owners and tax, and leaves the builder's assessment from the same date."""
    from app.db.ptx_models import PtxPropertyLink
    from .assess import (
        calculate, check_owner_shares, create_property, effective_period_start, new_assessment, property_details, raise_missing_demands, record_change,
        revise_raised_demands, secure_parties, set_floors,
    )
    from .cases import record_retire
    from .revise import carry_limit, reassess_now, sheet_of, assessment_in_force
    units = (await db.execute(select(PtxBuilderUnit).where(PtxBuilderUnit.project_id == p.id).order_by(PtxBuilderUnit.unit_no))).scalars().all()
    unit = next((u for u in units if u.unit_no == unit_no.strip().upper()), None)
    if unit is None:
        raise not_found(f"{p.name} has no unit {unit_no}.")
    if unit.status == "SOLD":
        raise conflict(f"Unit {unit.unit_no} was already sold by deed {unit.deed_no}.")
    if sale.deed_date > today():
        raise bad_request("The deed date is in the future.")
    prop = await db.get(PtxProperty, p.property_id)
    if prop.status != "ACTIVE":
        raise bad_request(f"The builder's property is {prop.status.lower()}.")
    owners = secure_parties([b.model_dump(by_alias=True) for b in sale.buyers])
    check_owner_shares(owners)
    start = await effective_period_start(db, ctx.tenant_id, today())
    base = property_details(prop)
    base.pop("propertyId")
    details = {**base, "siteAreaSqyd": float(unit.land_share_sqyd), "unitNo": unit.unit_no, "complexName": prop.complex_name, "footprintId": None,
               "doorNo": f"{prop.door_no or ''}/{unit.unit_no}".lstrip("/"), "address": f"Unit {unit.unit_no}, {prop.address}", "exemptionCode": None, "exemptionDocument": None}
    floors = _unsold_floors([unit])
    flat = await create_property(db, ctx.username, prop.tenant_id, prop.sub_tenant_id, details, floors, owners, [], "BUILDER_SALE", start, sale.deed_no)
    ids = await ensure_ids(db, ctx.username, flat)
    ids.land_share_sqyd, ids.land_share_percent = unit.land_share_sqyd, unit.share_percent
    before = await assessment_in_force(db, prop.id)
    calc = carry_limit(await calculate(db, prop.tenant_id, {**details, "propertyId": flat.id}, floors, start, before.rate_table_id if before else None), sheet_of(before))
    await new_assessment(db, ctx.username, flat, "NEW", calc, start, "FINAL")
    db.add(PtxPropertyLink(tenant_id=prop.tenant_id, parent_id=prop.id, child_id=flat.id, kind="BUILDER_SALE", application_no=p.project_no))
    unit.status, unit.property_id, unit.deed_no, unit.deed_date = "SOLD", flat.id, sale.deed_no, sale.deed_date
    unit.sold_by, unit.sold_at = ctx.username, utcnow()
    left = [u for u in units if u.status != "SOLD"]
    why = f"Unit {unit.unit_no} sold by deed {sale.deed_no}"
    await db.flush()
    if left:
        record_change(db, ctx.username, prop, "site_area_sqyd", sum((u.land_share_sqyd for u in left), Decimal("0")), why)
        await set_floors(db, ctx.username, prop, _unsold_floors(left), start, why)
        await db.flush()
        await reassess_now(db, ctx, prop, "BUILDER", start, "Flat sold by the builder", why)
    else:
        nothing = {"annualTax": Decimal("0.00"), "components": {}, "rateTable": None,
                   "sheet": {"lines": [], "annualTax": 0.0, "components": {}, "effectiveFrom": start.isoformat(), "rateZone": None, "steps": ["Every flat is sold and taxed in its owner's name."]}}
        await new_assessment(db, ctx.username, prop, "BUILDER", nothing, start, "FINAL")
        await revise_raised_demands(db, ctx, prop, start, why)
        await record_retire(db, ctx.username, prop, "SUBDIVIDED", p.project_no)
        p.status = "CLOSED"
    await raise_missing_demands(db, ctx, flat)
    emit_event(db, prop.tenant_id, "assessment.approved", flat.id, {"upin": flat.upin, "kind": "NEW", "annualTax": float(calc["annualTax"]), "effectiveFrom": start.isoformat()})
    audit(db, ctx, "BUILDER_UNIT_SOLD", "property", flat.id, None, {"projectNo": p.project_no, "unitNo": unit.unit_no, "deedNo": sale.deed_no, "upin": flat.upin})
    return flat


@router.post("/builder-projects/{number}/units/{unit_no}/sell")
async def record_sale(number: str, unit_no: str, payload: UnitSaleIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("builder.manage")
    p = await _project(db, ctx, number, lock=True)
    flat = await sell_unit(db, ctx, p, unit_no, payload)
    await db.commit()
    return {"newUpin": flat.upin, "project": await project_dict(db, p, (await ward_maps(db, ctx.tenant_id))[0], full=True)}

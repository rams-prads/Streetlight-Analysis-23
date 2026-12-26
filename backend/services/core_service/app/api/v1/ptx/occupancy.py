"""
Occupancy certificates from Building Permissions start the first assessment (SRS PTX-FR-002). Every certificate is kept here; when the link
is on the assessment opens by itself, otherwise an officer opens it. What the certificate does not say is asked, never guessed.
"""
import logging
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.db.gis_models import GisGeometry
from app.db.models import Ward
from app.db.ptx_models import PtxProperty, utcnow
from app.db.ptx_parcel_models import PtxOccupancyIntake
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx import ApplicationCreate
from app.schemas.ptx_parcels import OccupancyClose, OccupancyOpen
from .common import PtxAPIRoute, PtxContext, audit, bad_request, dumps, get_links, get_setting, load_property, loads, not_found, page, paginate, ptx_context, today, ward_maps

logger = logging.getLogger(__name__)
router = APIRouter(route_class=PtxAPIRoute)
SQFT_PER_SQM, SQYD_PER_SQM, FT_PER_M = 10.7639, 1.19599, 3.28084


async def receive_certificate(db: AsyncSession, a, part: Optional[Dict] = None) -> PtxOccupancyIntake:
    """
    Called by Building Permissions in the same transaction that issues the certificate. `part` carries what the certificate itself says: its number, the
    units with their floor, use and area, and whether an earlier part of the same building already has one (SRS BPM-FR-015, 016).
    """
    part = part or {}
    ward_id = await db.scalar(select(Ward.id).where(Ward.tenant_id == a.tenant_id, Ward.ward_number == a.ward_no)) if a.ward_no is not None else None
    intake = PtxOccupancyIntake(tenant_id=a.tenant_id, oc_no=part.get("certificateNo") or a.oc_no, permit_no=a.permit_no,
                                project_name=a.project_name + (f", {part['partName']}" if part.get("partName") else ""), ward_id=ward_id, payload_json=dumps({
        "address": a.address, "lat": a.lat, "lng": a.lng, "buildingUse": a.building_use, "plotSqm": a.plot_sqm, "builtUpSqm": part.get("builtUpSqm") or a.built_up_sqm, "floors": a.floors,
        "cellars": a.cellars, "setbackFrontM": a.setback_front_m, "roadWidthM": a.road_width_m, "ownerName": a.applicant_name, "ownerMobile": a.applicant_mobile,
        "issuedAt": part.get("issuedAt") or a.oc_issued_at, "units": part.get("units"), "later": bool(part.get("later"))}))
    db.add(intake)
    await db.flush()
    return intake


async def open_by_link(db: AsyncSession, tenant_id: str, sub_tenant_id: Optional[str], intake_id: str) -> None:
    """After the certificate is saved: opens the assessment when the link is on. A problem here never touches the certificate."""
    if not (await get_links(db, tenant_id)).get("I-03", {}).get("enabled"):
        return
    robot = PtxContext(tenant_id=tenant_id, sub_tenant_id=sub_tenant_id, user={}, username="building-permission-link", roles={"super_admin"}, ip=None)
    try:
        await _open(db, robot, intake_id, OccupancyOpen())
    except HTTPException as exc:
        await db.rollback()
        intake = await db.get(PtxOccupancyIntake, intake_id)
        intake.status, intake.message = "NEEDS_DETAILS", str(exc.detail)
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Property Tax could not open the assessment for occupancy certificate %s", intake_id)


async def _plot_under(db: AsyncSession, tenant_id: str, lng: Optional[float], lat: Optional[float]) -> Optional[PtxProperty]:
    """The vacant plot on record at the certificate's place."""
    if lng is None or lat is None:
        return None
    for prop, shape in (await db.execute(select(PtxProperty, GisGeometry.geometry).join(GisGeometry, GisGeometry.ref_id == PtxProperty.id).where(
            GisGeometry.tenant_id == tenant_id, GisGeometry.kind == "PARCEL", PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE",
            PtxProperty.property_type == "VACANT_LAND", GisGeometry.min_lng <= lng, GisGeometry.max_lng >= lng, GisGeometry.min_lat <= lat, GisGeometry.max_lat >= lat))).all():
        if geo.contains(shape, lng, lat):
            return prop
    return None


def _floors_of(units: List[Dict], rule: Dict, asked: Optional[str], usual: str, construction: str) -> List[Dict]:
    """One row per floor and use. The biggest use of a floor is the floor; any other use on it is a part of it."""
    area: Dict[int, Dict[str, float]] = {}
    for u in units:
        code = asked or (rule.get("useByBuildingUse") or {}).get(u["use"], usual)
        area.setdefault(int(u["floorNo"]), {})
        area[int(u["floorNo"])][code] = area[int(u["floorNo"])].get(code, 0) + float(u["areaSqm"])
    return [{"floorNo": n, "usageCode": code, "constructionCode": construction, "builtupSqft": round(sqm * SQFT_PER_SQM, 2), "occupancy": "OWNER", "portion": "PART" if i else "FULL"}
            for n, uses in sorted(area.items()) for i, (code, sqm) in enumerate(sorted(uses.items(), key=lambda x: (-x[1], x[0])))]


def _add_floors(have: List[Dict], more: List[Dict]) -> List[Dict]:
    """A floor that is already there with the same use gets bigger; anything else is a new row."""
    out = [dict(f) for f in have]
    for f in more:
        same = next((x for x in out if x["floorNo"] == f["floorNo"] and x["usageCode"] == f["usageCode"] and x["constructionCode"] == f["constructionCode"] and (x.get("portion") or "FULL") == f["portion"]
                     and not x.get("declaredAccommodation")), None)
        if same is None:
            out.append(f)
        else:
            same["builtupSqft"] = round(float(same["builtupSqft"]) + f["builtupSqft"], 2)
    return out


async def _open(db: AsyncSession, ctx: PtxContext, intake_id: str, given: OccupancyOpen) -> PtxOccupancyIntake:
    from .assess import current_floors
    from .cases import file_case
    intake = await db.scalar(select(PtxOccupancyIntake).where(PtxOccupancyIntake.id == intake_id, PtxOccupancyIntake.tenant_id == ctx.tenant_id).with_for_update())
    if intake is None:
        raise not_found("Occupancy certificate not found.")
    if intake.status in ("OPENED", "CLOSED"):
        raise bad_request("This certificate has already been dealt with.")
    d, rule = loads(intake.payload_json, {}), await get_setting(db, ctx.tenant_id, "occupancyCertificates")
    known = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == ctx.tenant_id, or_(
        PtxProperty.occupancy_certificate_no == intake.oc_no, PtxProperty.building_permission_no == intake.permit_no)).limit(1))
    later = bool(d.get("later"))  # another part of a building whose first part has a certificate
    if later and known is None:
        known = await load_property(db, ctx, upin=given.upin) if given.upin else None
        if known is None:
            raise bad_request("The first part of this building is still being assessed. Open this one when it has its property number.")
    if known is not None and not later:
        intake.status, intake.property_id, intake.message = "CLOSED", known.id, f"Already assessed as {known.upin}."
        await db.commit()
        return intake
    use = given.usage_code or (rule.get("useByBuildingUse") or {}).get(d["buildingUse"])
    construction = given.construction_code or rule.get("constructionCode")
    ward_id = given.ward_id or intake.ward_id
    plot = known if later else await load_property(db, ctx, upin=given.upin) if given.upin else await _plot_under(db, ctx.tenant_id, d.get("lng"), d.get("lat"))
    ward_id = plot.ward_id if plot is not None else ward_id
    asks = [text for ok, text in ((ward_id, "the ward"), (use, "the use of the building"), (construction, "the construction type"), (d.get("ownerName"), "the owner")) if not ok]
    if asks:
        raise bad_request("The certificate does not say " + ", ".join(asks) + ". Fill it in to open the assessment.")
    if plot is not None and not later and plot.property_type != "VACANT_LAND":
        raise bad_request(f"{plot.upin} is not vacant land.")
    levels = list(range(-int(d.get("cellars") or 0), max(int(d["floors"]), 1)))
    area = round(float(d["builtUpSqm"]) * SQFT_PER_SQM / len(levels), 2)
    ground = (rule.get("groundFloorUse") or {}).get(d["buildingUse"], use)
    floors = [{"floorNo": n, "usageCode": ground if n == 0 and not given.usage_code else use, "constructionCode": construction, "builtupSqft": area, "occupancy": "OWNER"} for n in levels]
    if d.get("units"):  # the certificate lists every unit, so the floors are theirs
        floors = _floors_of(d["units"], rule, use if given.usage_code else None, use, construction)
    if later:
        floors = _add_floors([{k: v for k, v in f.items() if k not in ("segmentNo", "occupant")} for f in await current_floors(db, known.id)], floors)
    prop = {"propertyType": "BUILT", "wardId": ward_id, "address": d["address"], "latitude": d.get("lat"), "longitude": d.get("lng"), "constructionYear": today().year,
            "siteAreaSqyd": round(float(d["plotSqm"]) * SQYD_PER_SQM, 2), "buildingPermissionNo": intake.permit_no, "occupancyCertificateNo": intake.oc_no,
            "approvedSetbackFt": round(float(d["setbackFrontM"]) * FT_PER_M, 1) if d.get("setbackFrontM") else None}
    mobile = "".join(ch for ch in (d.get("ownerMobile") or "") if ch.isdigit())[-10:] or None
    request = {"appType": "NEW_ASSESSMENT", "channel": "COUNTER", "consent": True, "applicantName": d["ownerName"], "mobileNumber": mobile, "floors": floors,
               "documents": [f"Occupancy certificate {intake.oc_no}"], "reason": f"Occupancy certificate {intake.oc_no} for {intake.project_name}"}
    if later:  # the same property has grown
        request.update({"appType": "REASSESSMENT", "upin": known.upin, "property": {"occupancyCertificateNo": intake.oc_no}})
    elif plot is not None:  # the land already has a number: the same property now has a building
        request.update({"appType": "REASSESSMENT", "upin": plot.upin, "property": {k: v for k, v in prop.items() if k not in ("wardId", "address", "latitude", "longitude")}})
    else:
        request.update({"property": prop, "owners": [{"fullName": d["ownerName"], "mobileNumber": mobile}]})
    case = await file_case(ApplicationCreate.model_validate(request), ctx, db)
    intake = await db.get(PtxOccupancyIntake, intake_id)
    intake.status, intake.application_no, intake.property_id = "OPENED", case["applicationNo"], plot.id if plot is not None else None
    intake.message = f"Added to {known.upin}, which already has its first part." if later else (f"{plot.upin} was vacant land; the building is being assessed on it." if plot is not None else "First assessment opened. The inspector measures every floor.")
    intake.handled_by, intake.handled_at = ctx.username, utcnow()
    audit(db, ctx, "OCCUPANCY_OPENED", "occupancy", intake.id, None, {"ocNo": intake.oc_no, "applicationNo": intake.application_no})
    await db.commit()
    return intake


def intake_dict(i: PtxOccupancyIntake, wards: Dict, upin: Optional[str] = None) -> Dict:
    d, w = loads(i.payload_json, {}), wards.get(i.ward_id, {})
    return {"id": i.id, "ocNo": i.oc_no, "permitNo": i.permit_no, "projectName": i.project_name, "wardId": i.ward_id, "wardNumber": w.get("wardNumber"), "wardName": w.get("wardName"),
            "address": d.get("address"), "buildingUse": d.get("buildingUse"), "plotSqyd": round(float(d.get("plotSqm") or 0) * SQYD_PER_SQM, 1),
            "builtupSqft": round(float(d.get("builtUpSqm") or 0) * SQFT_PER_SQM, 1), "floors": d.get("floors"), "ownerName": d.get("ownerName"), "status": i.status,
            "message": i.message, "applicationNo": i.application_no, "upin": upin, "receivedAt": i.received_at}


@router.get("/occupancy-certificates")
async def list_certificates(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                            ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("case.view")
    stmt = select(PtxOccupancyIntake, PtxProperty.upin).outerjoin(PtxProperty, PtxProperty.id == PtxOccupancyIntake.property_id).where(
        PtxOccupancyIntake.tenant_id == ctx.tenant_id, or_(ctx.ward_filter(PtxOccupancyIntake.ward_id), PtxOccupancyIntake.ward_id.is_(None)))
    if status == "TODO":
        stmt = stmt.where(PtxOccupancyIntake.status.in_(["WAITING", "NEEDS_DETAILS"]))
    elif status:
        stmt = stmt.where(PtxOccupancyIntake.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(PtxOccupancyIntake.oc_no.ilike(like), PtxOccupancyIntake.permit_no.ilike(like), PtxOccupancyIntake.project_name.ilike(like),
                              PtxOccupancyIntake.application_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(PtxOccupancyIntake.received_at.desc()), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([intake_dict(i, wards, upin) for i, upin in rows], total, skip, limit)


@router.post("/occupancy-certificates/{intake_id}/open")
async def open_certificate(intake_id: str, payload: OccupancyOpen, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("case.create")
    ctx.require("case.view")
    i = await _open(db, ctx, intake_id, payload)
    return intake_dict(i, (await ward_maps(db, ctx.tenant_id))[0])


@router.post("/occupancy-certificates/{intake_id}/close")
async def close_certificate(intake_id: str, payload: OccupancyClose, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("builder.manage")
    i = await db.scalar(select(PtxOccupancyIntake).where(PtxOccupancyIntake.id == intake_id, PtxOccupancyIntake.tenant_id == ctx.tenant_id))
    if i is None:
        raise not_found("Occupancy certificate not found.")
    if i.status in ("OPENED", "CLOSED"):
        raise bad_request("This certificate has already been dealt with.")
    i.status, i.message, i.handled_by, i.handled_at = "CLOSED", payload.reason.strip(), ctx.username, utcnow()
    audit(db, ctx, "OCCUPANCY_CLOSED", "occupancy", i.id, None, {"ocNo": i.oc_no, "reason": payload.reason})
    await db.commit()
    return intake_dict(i, (await ward_maps(db, ctx.tenant_id))[0])

"""
The register told to the other modules (SRS TRL-FR-002, 009, 011, 018; I-27, I-22, I-04). Every issue, change, move, closing, suspension and renewal passes through
`publish`, which has Property Tax open or end the part of the building, User Charges its account, the fire cell its building and Water its list, all in the same
minute, and keeps what each of them did. Nothing here can stop a licence. What Property Tax could not record waits for a person, or for the next try.
"""
import datetime
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import conflict, dumps, loads, not_found, page, paginate
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlApplication, TrlEstablishment, TrlTradeCategory
from app.db.trl_more_models import TrlEnterprise, TrlPublication, TrlSpot
from app.schemas.trl_more import SpotIn

from .common import TrlContext, audit, get_setting, trl_context

router = APIRouter()
log = logging.getLogger(__name__)
LIVE = ("IN_FORCE", "SUSPENDED")
WHY = {"ISSUED": "Licence issued", "CHANGED": "Licence changed", "MOVED": "Moved", "CLOSED": "Closed", "CANCELLED": "Cancelled", "SUSPENDED": "Suspended",
       "RESTORED": "In force again", "RENEWED": "Renewed", "ENDED": "Year ended, not renewed", "PLACE": "Place in the building recorded", "AGAIN": "Tried again"}
MODULES = {"PTX": "Property Tax", "UCH": "User Charges", "WTR": "Water", "FNC": "Fire NOC"}


async def spot_of(db: AsyncSession, est_id: Optional[str] = None, app_id: Optional[str] = None) -> Optional[TrlSpot]:
    stmt = select(TrlSpot).where(TrlSpot.establishment_id == est_id, TrlSpot.is_current.is_(True)) if est_id else select(TrlSpot).where(TrlSpot.application_id == app_id)
    return await db.scalar(stmt.order_by(TrlSpot.created_at.desc()).limit(1))


async def spot_view(db: AsyncSession, tenant_id: str, s: Optional[TrlSpot]) -> Optional[Dict[str, Any]]:
    if s is None:
        return None
    kinds = {k["code"]: k["name"] for k in await get_setting(db, tenant_id, "spotKinds")}
    where = "On the roof" if s.on_roof else "" if s.floor_no is None else "Ground floor" if s.floor_no == 0 else f"Basement {-s.floor_no}" if s.floor_no < 0 else f"Floor {s.floor_no}"
    return {"kind": s.kind, "kindName": kinds.get(s.kind) if s.kind != "WHOLE" else None, "onRoof": s.on_roof, "floorNo": s.floor_no, "where": where}


async def record_of(db: AsyncSession, est: TrlEstablishment) -> Dict[str, Any]:
    """The licence as other departments read it: what it is, where, how large, and until when."""
    cat = await db.get(TrlTradeCategory, est.category_id)
    ward = await db.get(Ward, est.ward_id)
    e = await db.scalar(select(TrlEnterprise).where(TrlEnterprise.establishment_id == est.id).limit(1))
    return {"licenceNo": est.licence_no, "name": est.name, "ownerName": est.owner_name, "status": est.status, "validTo": est.valid_to.isoformat() if est.valid_to else None,
            "closedOn": est.closed_on.isoformat() if est.closed_on else None, "categoryCode": cat.code if cat else None, "category": cat.name if cat else None, "classCode": cat.class_code if cat else None,
            "risk": cat.risk if cat else None, "areaSqft": est.area_sqft, "capacity": est.units or None, "upin": est.property_upin, "doorNo": est.door_no, "roadName": est.road_name,
            "wardNumber": ward.ward_number if ward else None, "wardName": ward.ward_name if ward else None, "spot": await spot_view(db, est.tenant_id, await spot_of(db, est.id)),
            "enterprise": {"kind": e.kind, "scale": e.scale} if e else None}


async def _home_based(db: AsyncSession, est: TrlEstablishment, cat: Optional[TrlTradeCategory]) -> bool:
    if cat is None or not est.ptx_property_id:
        return False
    if await db.scalar(select(TrlEnterprise.id).where(TrlEnterprise.establishment_id == est.id, TrlEnterprise.kind == "HOME_BASED").limit(1)):
        return True
    from app.db.ptx_models import PtxFloor
    from .requirements import is_home_based
    rows = (await db.execute(select(PtxFloor.usage_code, PtxFloor.builtup_sqft).where(PtxFloor.property_id == est.ptx_property_id, PtxFloor.is_current.is_(True)))).all()
    return {u for u, _ in rows} == {"RESIDENTIAL"} and is_home_based(await get_setting(db, est.tenant_id, "requirements"), cat, est.area_sqft, float(sum(a or 0 for _, a in rows)))


async def _property_tax(db: AsyncSession, est: TrlEstablishment) -> Dict[str, str]:
    from app.api.v1.ptx.segments import trade_changed
    cat, spot = await db.get(TrlTradeCategory, est.category_id), await spot_of(db, est.id)
    use, kinds = await get_setting(db, est.tenant_id, "taxUse"), {k["code"]: k for k in await get_setting(db, est.tenant_id, "spotKinds")}
    app = await db.scalar(select(TrlApplication.tenure).where(TrlApplication.establishment_id == est.id, TrlApplication.tenure.isnot(None)).order_by(TrlApplication.created_at.desc()).limit(1))
    state, text = await trade_changed(db, est.tenant_id, {
        "licenceNo": est.licence_no, "propertyId": est.ptx_property_id, "live": est.status in LIVE, "areaSqft": est.area_sqft, "use": (use.get("byClass") or {}).get(cat.class_code if cat else "") or use["default"],
        "rooftopType": kinds.get(spot.kind, {}).get("rooftopType") or "HOARDING" if spot and spot.on_roof else None, "floorNo": spot.floor_no if spot else None, "occupant": est.name[:150], "mobile": est.owner_mobile,
        "tenant": app != "OWN", "home": await _home_based(db, est, cat)})
    return {"module": "PTX", "state": state, "text": text}


async def _water(db: AsyncSession, est: TrlEstablishment) -> Dict[str, str]:
    from app.api.v1.water.trade_links import trade_changed
    return {"module": "WTR", "state": "DONE" if est.property_upin else "NONE", "text": await trade_changed(db, est, est.status in LIVE)}


async def _user_charges(db: AsyncSession, est: TrlEstablishment, actor: str) -> Dict[str, str]:
    from app.api.v1.uch.users import registers_changed
    from app.db.uch_models import UchUser
    await registers_changed(db, est.tenant_id, actor, trades=[est.id])
    await db.flush()
    u = await db.scalar(select(UchUser).where(UchUser.tenant_id == est.tenant_id, UchUser.source == "TRADE", UchUser.source_id == est.id).limit(1))
    text = "No waste charge account." if u is None else f"Waste charge account {u.user_no} is {'open' if u.status == 'ACTIVE' else 'closed'}."
    return {"module": "UCH", "state": "NONE" if u is None else "DONE", "text": text}


async def _fire(db: AsyncSession, est: TrlEstablishment) -> Dict[str, str]:
    from app.api.v1.fnc.trades import trade_changed
    return {"module": "FNC", "state": "DONE", "text": await trade_changed(db, est.tenant_id, est, est.status in LIVE)}


async def publish(db: AsyncSession, est: TrlEstablishment, actor: str, why: str) -> TrlPublication:
    """Tells every module at once. Each is asked on its own savepoint, so one that fails leaves the others and the licence as they are. Does not commit."""
    await db.flush()
    results: List[Dict[str, str]] = []
    for code, ask in (("PTX", lambda: _property_tax(db, est)), ("UCH", lambda: _user_charges(db, est, actor)), ("WTR", lambda: _water(db, est)), ("FNC", lambda: _fire(db, est))):
        try:
            async with db.begin_nested():
                results.append(await ask())
        except Exception:  # noqa: BLE001
            log.exception("%s was not told of licence %s", MODULES[code], est.licence_no)
            results.append({"module": code, "state": "WAIT", "text": f"{MODULES[code]} could not be told. It is tried again tonight."})
    for p in (await db.execute(select(TrlPublication).where(TrlPublication.establishment_id == est.id, TrlPublication.waiting.is_(True)))).scalars().all():
        p.waiting = False
    row = TrlPublication(tenant_id=est.tenant_id, establishment_id=est.id, licence_no=est.licence_no, why=why, record_json=dumps(await record_of(db, est)), results_json=dumps(results),
                         waiting=any(r["state"] == "WAIT" for r in results), created_by=actor)
    db.add(row)
    await db.flush()
    return row


async def try_again(db: AsyncSession, tenant_id: str) -> int:
    """The nightly try of what still waits. A row is added only when something moved."""
    n = 0
    for p in (await db.execute(select(TrlPublication).where(TrlPublication.tenant_id == tenant_id, TrlPublication.waiting.is_(True)))).scalars().all():
        est = await db.get(TrlEstablishment, p.establishment_id)
        said = await _property_tax(db, est)
        before = next((r["text"] for r in loads(p.results_json, []) if r["module"] == "PTX"), None)
        if said["state"] != "WAIT" or said["text"] != before:
            await publish(db, est, "system", "AGAIN")
            n += 1
    return n


def _iso(at: datetime.datetime) -> datetime.datetime:
    return at.replace(tzinfo=datetime.timezone.utc)


def publication_json(p: TrlPublication) -> Dict[str, Any]:
    return {"id": p.id, "licenceNo": p.licence_no, "name": loads(p.record_json, {}).get("name"), "why": p.why, "whyText": WHY.get(p.why, p.why), "at": _iso(p.created_at), "waiting": p.waiting,
            "results": [{**r, "moduleName": MODULES.get(r["module"], r["module"])} for r in loads(p.results_json, [])]}


async def _est(db: AsyncSession, tenant_id: str, licence_no: str, lock: bool = False) -> TrlEstablishment:
    stmt = select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id, func.upper(TrlEstablishment.licence_no) == licence_no.strip().upper())
    est = await db.scalar(stmt.with_for_update() if lock else stmt)
    if est is None:
        raise not_found(f"No trade holds licence {licence_no}.")
    return est


@router.get("/master")
async def establishment_master(search: Optional[str] = Query(None), since: Optional[datetime.datetime] = Query(None), licence_no: Optional[str] = Query(None, alias="licenceNo"), upin: Optional[str] = Query(None),
                               live: Optional[bool] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The establishment master other modules read: each licence once, as it stands. `since`: only those changed after that moment."""
    ctx.require("register.view")
    E = TrlEstablishment
    stmt = select(E).where(E.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(E.name.ilike(like), E.licence_no.ilike(like), E.property_upin.ilike(like)))
    if since:
        moment = since.astimezone(datetime.timezone.utc).replace(tzinfo=None) if since.tzinfo else since
        stmt = stmt.where(or_(E.updated_at > moment, E.id.in_(select(TrlPublication.establishment_id).where(TrlPublication.tenant_id == ctx.tenant_id, TrlPublication.created_at > moment))))
    if licence_no:
        stmt = stmt.where(func.upper(E.licence_no) == licence_no.strip().upper())
    if upin:
        stmt = stmt.where(E.property_upin == upin.strip().upper())
    if live is not None:
        stmt = stmt.where(E.status.in_(LIVE) if live else E.status.notin_(LIVE))
    rows, total = await paginate(db, stmt.order_by(E.licence_no), skip, limit)
    return page([{**await record_of(db, e), "changedAt": _iso(e.updated_at)} for (e,) in rows], total, skip, limit)


@router.get("/publications")
async def list_publications(waiting: Optional[bool] = Query(None), licence_no: Optional[str] = Query(None, alias="licenceNo"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                            limit: int = Query(20, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What the other modules were told and did, newest first; `waiting` keeps those a person has to look at."""
    ctx.require("publish.view")
    P = TrlPublication
    stmt = select(P).where(P.tenant_id == ctx.tenant_id)
    if waiting is not None:
        stmt = stmt.where(P.waiting.is_(waiting))
    if licence_no:
        stmt = stmt.where(P.licence_no == licence_no.strip().upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(P.licence_no.ilike(like), P.establishment_id.in_(select(TrlEstablishment.id).where(TrlEstablishment.tenant_id == ctx.tenant_id, TrlEstablishment.name.ilike(like)))))
    rows, total = await paginate(db, stmt.order_by(P.created_at.desc(), P.id), skip, limit)
    held = await db.scalar(select(func.count(P.id)).where(P.tenant_id == ctx.tenant_id, P.waiting.is_(True))) or 0
    return {**page([publication_json(p) for (p,) in rows], total, skip, limit), "waiting": held, "canManage": ctx.can("publish.manage")}


@router.get("/establishments/{licence_no}/place")
async def get_place(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Where in its building the trade is, the floors there are to choose from, and the last thing the other modules were told."""
    ctx.require("register.view")
    est = await _est(db, ctx.tenant_id, licence_no)
    last = await db.scalar(select(TrlPublication).where(TrlPublication.establishment_id == est.id).order_by(TrlPublication.created_at.desc()).limit(1))
    return {"spot": await spot_view(db, ctx.tenant_id, await spot_of(db, est.id)), "kinds": await get_setting(db, ctx.tenant_id, "spotKinds"), "floors": await floors_of(db, est.ptx_property_id),
            "last": publication_json(last) if last else None, "canChange": ctx.can("publish.manage") and est.status in LIVE and bool(est.ptx_property_id)}


async def floors_of(db: AsyncSession, property_id: Optional[str]) -> List[int]:
    from app.db.ptx_models import PtxFloor
    if not property_id:
        return []
    rows = (await db.execute(select(PtxFloor.floor_no).where(PtxFloor.property_id == property_id, PtxFloor.is_current.is_(True), PtxFloor.portion != "ROOFTOP").distinct())).scalars().all()
    return sorted(rows)


async def check_spot(db: AsyncSession, tenant_id: str, property_id: Optional[str], given: SpotIn) -> Dict[str, Any]:
    """The place as it is kept, or a refusal: a known kind, and a floor the building has."""
    from app.core.module_kit import bad_request
    kinds = {k["code"]: k for k in await get_setting(db, tenant_id, "spotKinds")}
    if given.kind != "WHOLE" and given.kind not in kinds:
        raise bad_request("Choose what the part of the building holds.")
    roof = bool(given.on_roof or kinds.get(given.kind, {}).get("roof"))
    floors = await floors_of(db, property_id)
    if not roof and given.floor_no is not None and floors and given.floor_no not in floors:
        raise bad_request(f"This property has no floor {given.floor_no} on record.")
    if not roof and given.floor_no is None and given.kind != "WHOLE":
        raise bad_request("Say which floor this part of the building is on.")
    return {"kind": given.kind, "on_roof": roof, "floor_no": None if roof else given.floor_no}


@router.post("/establishments/{licence_no}/place")
async def set_place(licence_no: str, payload: SpotIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The officer records the floor or roof the trade uses, and Property Tax is told at once."""
    ctx.require("publish.manage")
    est = await _est(db, ctx.tenant_id, licence_no, lock=True)
    if est.status not in LIVE:
        raise conflict("This licence is not in force.")
    values, now = await check_spot(db, ctx.tenant_id, est.ptx_property_id, payload), await spot_of(db, est.id)
    if now is None:
        db.add(TrlSpot(tenant_id=ctx.tenant_id, establishment_id=est.id, **values))
    else:
        now.kind, now.on_roof, now.floor_no = values["kind"], values["on_roof"], values["floor_no"]
    p = await publish(db, est, ctx.username, "PLACE")
    audit(db, ctx, "PLACE", "establishment", est.id, None, values)
    await db.commit()
    return {"publication": publication_json(p), "message": next(r["text"] for r in loads(p.results_json, []) if r["module"] == "PTX")}


@router.post("/establishments/{licence_no}/publish")
async def publish_again(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publish.manage")
    p = await publish(db, await _est(db, ctx.tenant_id, licence_no, lock=True), ctx.username, "AGAIN")
    await db.commit()
    return {"publication": publication_json(p), "message": "Some of it still needs a person." if p.waiting else "Every module has it now."}

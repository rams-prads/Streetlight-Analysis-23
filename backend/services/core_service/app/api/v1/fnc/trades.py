"""
Fire NOC and Trade Licences (SRS FNC-FR-006, I-04, I-22): what the register says about the NOC a trader gives, and which licensed trades should have one and do not.

A number the register does not know only asks the officer to look: trades from before this register hold older numbers. A NOC the register knows to have ended or
been withdrawn, and a sealed building, stop a licence.
"""
from collections import defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import day_text, page, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db
from app.db.trl_models import TrlCategoryNeed, TrlEstablishment, TrlRegistration, TrlTradeCategory

from .rules import Ctx, fnc_ctx, iso, need_staff, settings_of

router = APIRouter()
SQM_PER_SQFT = 0.092903


async def fire_state(db: AsyncSession, tenant_id: str, number: Optional[str], *, upin: Optional[str] = None, licence_no: Optional[str] = None) -> Dict[str, Any]:
    """
    For Trade Licences. `state`: VALID, ENDED, WITHDRAWN, SEALED, OTHER_PLACE (given for another property) or UNKNOWN. `stops`: no licence on this.
    `newer`: a valid NOC of the same property when the given one is not good.
    """
    A, B, now = FncApplication, FncBuilding, utcnow()
    given = (number or "").strip().upper()
    a = await db.scalar(select(A).where(A.tenant_id == tenant_id, A.certificate_no == given, A.kind.notin_(("PROVISIONAL", "EVENT"))).limit(1)) if given else None
    upin = (upin or "").strip().upper() or None
    same = [x for x in (B.app_no == a.app_no if a else None, B.licence_no == licence_no if licence_no else None, and_(B.upin == upin, B.part.is_(None)) if upin else None) if x is not None]
    sealed = await db.scalar(select(B).where(B.tenant_id == tenant_id, B.state == "SEALED", or_(*same)).limit(1)) if same else None
    mine = [x for x in (A.property_upin == upin if upin else None, A.app_no.in_(select(B.app_no).where(B.tenant_id == tenant_id, B.licence_no == licence_no)) if licence_no else None) if x is not None]
    newer = await db.scalar(select(A).where(A.tenant_id == tenant_id, or_(*mine), A.status == "ISSUED", A.valid_until >= now, A.kind.notin_(("PROVISIONAL", "EVENT"))).order_by(A.valid_until.desc()).limit(1)) if mine else None
    if sealed is not None:
        state, why = "SEALED", f"{sealed.name} is closed and sealed for fire safety"
    elif a is None:
        state, why = "UNKNOWN", f"{given} is not in the city's Fire NOC register" if given else "No Fire NOC number was given"
    elif a.status == "WITHDRAWN":
        state, why = "WITHDRAWN", f"{given} was withdrawn when the building was ordered closed"
    elif not a.valid_until or a.valid_until < now:
        state, why = "ENDED", f"{given} ended on {day_text(a.valid_until)}" if a.valid_until else f"{given} is not in force"
    elif upin and a.property_upin and a.property_upin != upin:
        state, why = "OTHER_PLACE", f"{given} was given for another property: {a.building_name}, {a.property_upin}"
    else:
        state, why = "VALID", f"{given} is in the Fire NOC register: {a.building_name}, valid to {day_text(a.valid_until)}"
    return {"state": state, "why": why, "stops": state in ("SEALED", "WITHDRAWN", "ENDED"), "validUntil": a.valid_until.date() if a and a.valid_until else None,
            "newer": newer.certificate_no if newer is not None and state != "VALID" and newer.certificate_no != given else None}


async def fire_stop(db: AsyncSession, est: TrlEstablishment) -> Optional[str]:
    """Why this trade's licence cannot be renewed for fire safety, if it cannot (SRS I-04)."""
    N, R = TrlCategoryNeed, TrlRegistration
    needs = await db.scalar(select(N.id).where(N.category_id == est.category_id, N.kind == "FIRE_NOC", or_(N.above_area.is_(None), N.above_area < est.area_sqft), or_(N.above_units.is_(None), N.above_units < est.units)).limit(1))
    number = await db.scalar(select(R.number).where(R.establishment_id == est.id, R.kind == "FIRE_NOC").order_by(R.created_at.desc()).limit(1))
    x = await fire_state(db, est.tenant_id, number, upin=est.property_upin, licence_no=est.licence_no)
    if x["state"] == "SEALED":
        return f"{x['why']}. The licence can be renewed once the fire cell opens it again."
    return f"The Fire NOC {x['why']}. Renew the Fire NOC first, then this licence." if needs and x["stops"] and not x["newer"] else None


async def trade_changed(db: AsyncSession, tenant_id: str, est: TrlEstablishment, live: bool) -> str:
    """The building or floor on the fire register that this licence runs in follows it: its name while it trades, and off the register when a part of a building closes."""
    B, N = FncBuilding, TrlCategoryNeed
    b = await db.scalar(select(B).where(B.tenant_id == tenant_id, B.licence_no == est.licence_no, B.state != "GONE").limit(1))
    if b is not None and not live:
        if b.part and b.state == "OK":
            b.state = "GONE"
            return f"{b.building_no} is taken off the fire register."
        b.licence_no = None
        return f"{b.building_no} stays on the fire register without this trade."
    if b is not None:
        b.name, b.owner_mobile = est.name if b.part else b.name, est.owner_mobile or b.owner_mobile
        return f"{b.building_no} on the fire register follows this licence."
    if live and await db.scalar(select(N.id).where(N.category_id == est.category_id, N.kind == "FIRE_NOC", or_(N.above_area.is_(None), N.above_area < est.area_sqft), or_(N.above_units.is_(None), N.above_units < est.units)).limit(1)):
        return "On the fire cell's list of trades that need a Fire NOC."
    return "No Fire NOC is needed for this trade at this size." if live else "It had no building on the fire register."


async def trades_needing(db: AsyncSession, tenant_id: str, search: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every licensed trade whose kind and size ask for a Fire NOC, with what the register has for it."""
    E, C, N, A, B, R, P, now = TrlEstablishment, TrlTradeCategory, TrlCategoryNeed, FncApplication, FncBuilding, TrlRegistration, PtxProperty, utcnow()
    q = select(E, C, P.latitude, P.longitude, P.address).join(C, C.id == E.category_id).join(N, and_(N.category_id == C.id, N.kind == "FIRE_NOC")).outerjoin(P, P.id == E.ptx_property_id).where(
        E.tenant_id == tenant_id, E.status.in_(("IN_FORCE", "NOT_RENEWED")), or_(N.above_area.is_(None), E.area_sqft > N.above_area), or_(N.above_units.is_(None), E.units > N.above_units))
    if search and search.strip():
        q = q.where(or_(*[c.ilike(f"%{search.strip()}%") for c in (E.name, E.licence_no, E.owner_name, E.road_name, C.name)]))
    rows = (await db.execute(q.order_by(E.name))).all()
    if not rows:
        return []
    numbers = {e: n for e, n in (await db.execute(select(R.establishment_id, R.number).where(R.tenant_id == tenant_id, R.kind == "FIRE_NOC", R.establishment_id.isnot(None)).order_by(R.created_at))).all()}
    nocs = defaultdict(list)
    for a in (await db.execute(select(A).where(A.tenant_id == tenant_id, A.issued_at.isnot(None), A.kind.notin_(("PROVISIONAL", "EVENT"))).order_by(A.valid_until))).scalars().all():
        nocs[a.certificate_no].append(a)
        if a.property_upin:
            nocs[a.property_upin].append(a)
        nocs[a.app_no].append(a)
    on = {b.licence_no: b for b in (await db.execute(select(B).where(B.tenant_id == tenant_id, B.licence_no.isnot(None), B.state != "GONE"))).scalars().all()}
    out = []
    for e, c, lat, lng, address in rows:
        b, given = on.get(e.licence_no), numbers.get(e.id)
        found = [a for k in (given.strip().upper() if given else None, b.app_no if b else None, e.property_upin) if k for a in nocs.get(k, [])]
        a = max(found, key=lambda x: (x.status == "ISSUED", x.valid_until or now), default=None)
        state = "NONE" if a is None else "WITHDRAWN" if a.status == "WITHDRAWN" else "VALID" if a.valid_until and a.valid_until >= now else "ENDED"
        if a is None and given:
            state = "UNKNOWN"
        out.append({"licenceNo": e.licence_no, "name": e.name, "ownerName": e.owner_name, "ownerMobile": e.owner_mobile, "category": c.name, "categoryCode": c.code, "address": address or ", ".join(x for x in (e.door_no, e.road_name) if x), "upin": e.property_upin,
                    "areaSqm": round(e.area_sqft * SQM_PER_SQFT, 1), "units": e.units, "state": state, "number": a.certificate_no if a else given, "validUntil": iso(a.valid_until) if a else None, "buildingNo": b.building_no if b else None, "latitude": lat, "longitude": lng})
    return out


@router.get("/trades")
async def list_trades(search: Optional[str] = Query(None), view: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """`view`: NONE (no NOC), UNKNOWN (a number the register does not have), ENDED or VALID. Without one, all but the valid."""
    need_staff(ctx)
    rows = await trades_needing(db, ctx.tenant_id, search)
    bad = {"NONE": ("NONE",), "UNKNOWN": ("UNKNOWN",), "ENDED": ("ENDED", "WITHDRAWN"), "VALID": ("VALID",)}
    counts = {"ALL": sum(r["state"] != "VALID" for r in rows), **{k: sum(r["state"] in v for r in rows) for k, v in bad.items()}}
    rows = [r for r in rows if (r["state"] in bad[view] if view in bad else r["state"] != "VALID")]
    rows.sort(key=lambda r: (("NONE", "ENDED", "WITHDRAWN", "UNKNOWN", "VALID").index(r["state"]), r["name"]))
    use = (await settings_of(db, ctx.tenant_id))["tradeUse"]
    return {**page([{**r, "occupancy": use.get(r["categoryCode"])} for r in rows[skip:skip + limit]], len(rows), skip, limit), "counts": counts}

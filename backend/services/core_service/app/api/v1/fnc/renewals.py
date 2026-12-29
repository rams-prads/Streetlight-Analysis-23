"""
Renewals, establishments and questions (SRS FNC-FR-005, 006, 007).

A renewal copies the building from the NOC it carries on from; the owner adds the maintenance contract, the last test and any change. An establishment is a
hotel, school or godown inside a property, held to the state's list of who needs a NOC. A question stops the clock until the owner answers.
"""
import datetime
import json
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, commas, conflict, day_text, not_found, today, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_safety_models import FncBuilding, FncEstablishment, FncQuery, FncRenewal
from app.db.ptx_models import PtxFloor, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlEstablishment
from app.schemas.auth import CamelModel

from .files import need_files
from .more import more_of
from .register import tell_owner
from .rules import Ctx, add_event, fee_for, fnc_ctx, get_app, grade, need_staff, next_number, settings_of, tell_all

router = APIRouter()
SQM_PER_SQFT = 0.092903


# ------------------------------------------------------------------------------------------------
# Renewals
# ------------------------------------------------------------------------------------------------

class RenewIn(CamelModel):
    contractor: str = Field(min_length=3, max_length=150)
    contract_no: str = Field(min_length=1, max_length=60)
    contract_to: datetime.date
    tested_on: datetime.date
    papers: List[str] = Field(min_length=1, max_length=10)
    occupants: Optional[int] = Field(None, ge=0, le=200_000)
    hazardous_storage: Optional[str] = Field(None, max_length=200)
    unchanged: bool = False


@router.post("/applications/{no}/renew", status_code=201)
async def renew(no: str, p: RenewIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """`no`: the application whose NOC is ending. Opens the renewal with the same building; the old NOC stays in force until its last day."""
    old, s, day = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id), today()
    said = await tell_all(db, old, s, ctx)
    if not said["can"]["renew"]:
        if said["renewedBy"]:
            raise conflict(f"This NOC is being renewed already: {said['renewedBy']}.")
        raise conflict(f"A NOC can be renewed in its last {s['reminderDays']} days, or after it has ended.")
    if not p.unchanged:
        raise bad_request("Confirm that the building is as it was: no floor, use or fire system changed. If something changed, apply for a new NOC.")
    if p.contract_to < day:
        raise bad_request("The maintenance contract has ended. Renew it first, then give its new last day.")
    if p.tested_on > day or (day - p.tested_on).days > 366:
        raise bad_request("The fire systems have to be tested within the last 12 months. Give the day of the last test.")
    hazard = p.hazardous_storage if p.hazardous_storage is None else p.hazardous_storage.strip()
    people, stored = old.occupants if p.occupants is None else p.occupants, old.hazardous_storage if hazard is None else hazard or None
    score, g, reasons = grade(s, old.occupancy, old.height_m, people, old.built_up_sqm, bool(stored))
    now = utcnow()
    a = FncApplication(tenant_id=old.tenant_id, sub_tenant_id=old.sub_tenant_id, app_no=f"{old.tenant_id}-FNC-{await next_number(db, old.tenant_id, 'application'):07d}", kind="RENEWAL", building_name=old.building_name, address=old.address,
                       ward_no=old.ward_no, lat=old.lat, lng=old.lng, property_upin=old.property_upin, occupancy=old.occupancy, height_m=old.height_m, floors=old.floors, built_up_sqm=old.built_up_sqm, occupants=people, hazardous_storage=stored,
                       applicant_name=old.applicant_name, applicant_mobile=old.applicant_mobile, applicant_username=old.applicant_username, channel="COUNTER" if ctx.staff else "PORTAL", risk_score=score, risk_grade=g,
                       risk_reasons_json=json.dumps(reasons), fee=fee_for(s, "RENEWAL", old.height_m, old.built_up_sqm, old.occupancy), status="FEE_DUE", checklist_json="{}", events_json="[]", created_at=now, updated_at=now)
    add_event(a, ctx.name, "RECEIVED", f"Renewal of {old.certificate_no}. Graded {g.lower()} risk ({score} points); fee Rs {commas(a.fee)}")
    db.add_all([a, FncRenewal(tenant_id=a.tenant_id, app_no=a.app_no, from_app_no=old.app_no, contractor=p.contractor.strip(), contract_no=p.contract_no.strip(), contract_to=p.contract_to, tested_on=p.tested_on,
                              papers_json=json.dumps(await need_files(db, ctx.tenant_id, [old.app_no], p.papers)))])
    was = (await more_of(db, a.tenant_id, [old.app_no]))[old.app_no].establishment
    if was is not None:
        db.add(FncEstablishment(tenant_id=a.tenant_id, app_no=a.app_no, kind=was.kind, part=was.part, usage_code=was.usage_code, beds=was.beds, licence_no=was.licence_no))
    add_event(old, ctx.name, "RENEWAL_ASKED", f"Renewal asked for: {a.app_no}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def valid_until(db: AsyncSession, s: Dict[str, Any], a: FncApplication, now: datetime.datetime) -> datetime.datetime:
    """The last day of a NOC given now. A renewal given early runs on from the old one, so nobody loses days by asking in time."""
    if a.kind == "EVENT" and a.event_to:
        return a.event_to
    start, r = now, (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no].renewal
    if r is not None:
        old = await db.scalar(select(FncApplication.valid_until).where(FncApplication.tenant_id == a.tenant_id, FncApplication.app_no == r.from_app_no))
        start = max(now, old) if old else now
    return start + datetime.timedelta(days=365 * s["validityYears"][a.risk_grade])


async def remind(db: AsyncSession, s: Dict[str, Any], tenant_id: str) -> int:
    """Owners hear before their NOC ends: once for each step, and once after it has. Does not commit."""
    A, now, n = FncApplication, utcnow(), 0
    steps = sorted((int(d) for d in s["reminders"]), reverse=True)
    rows = (await db.execute(select(A).where(A.tenant_id == tenant_id, A.status == "ISSUED", A.kind.in_(("FINAL", "RENEWAL", "ESTABLISHMENT")), A.valid_until <= now + datetime.timedelta(days=steps[0]), A.valid_until >= now - datetime.timedelta(days=60)))).scalars().all()
    more = await more_of(db, tenant_id, [a.app_no for a in rows])
    current = set((await db.execute(select(FncBuilding.app_no).where(FncBuilding.tenant_id == tenant_id, FncBuilding.app_no.in_([a.app_no for a in rows]), FncBuilding.state != "GONE"))).scalars().all()) if rows else set()
    for a in rows:
        if more[a.app_no].renewed_by is not None or a.app_no not in current:
            continue
        left, end = (a.valid_until - now).days, f"{day_text(a.valid_until)}"
        if a.valid_until < now:
            step, en, te = "ENDED", f"The Fire NOC of {a.building_name} ended on {end}. Renew it now from your Fire NOC page.", f"{a.building_name} ఫైర్ ఎన్ఓసి గడువు {a.valid_until:%d-%m-%Y} న ముగిసింది. ఇప్పుడే మీ పేజీ నుండి పునరుద్ధరించండి."
        else:
            step = str(min(x for x in steps if left <= x) if left <= steps[0] else steps[0])
            en, te = f"The Fire NOC of {a.building_name} ends on {end}. Renew it in time with your maintenance contract and test records.", f"{a.building_name} ఫైర్ ఎన్ఓసి {a.valid_until:%d-%m-%Y} న ముగుస్తుంది. నిర్వహణ ఒప్పందం, పరీక్ష రికార్డులతో సకాలంలో పునరుద్ధరించండి."
        n += await tell_owner(db, a, "NOC_ENDING", en, te, once=f"{a.app_no}:{step}")
    return n


# ------------------------------------------------------------------------------------------------
# Establishments
# ------------------------------------------------------------------------------------------------

class EstablishmentIn(CamelModel):
    kind: str
    part: str = Field(min_length=2, max_length=150)
    usage_code: Optional[str] = Field(None, max_length=40)
    beds: Optional[int] = Field(None, ge=0, le=20_000)
    licence_no: Optional[str] = Field(None, max_length=30)


def notified(s: Dict[str, Any], kind: str, beds: Optional[int], height_m: float, sqm: float) -> Tuple[Dict[str, Any], bool, str]:
    """(the kind, whether it needs a NOC, why). A kind without limits always does."""
    k = next((x for x in s["establishments"] if x["code"] == kind), None)
    if k is None:
        raise bad_request("Choose the kind of establishment.")
    if k.get("beds") and beds is None:
        raise bad_request("Give the number of beds.")
    lim = k.get("from")
    if not lim:
        return k, True, f"{k['en']}: needed whatever its size"
    over = [t for t, hit in ((f"{beds} beds, from {lim.get('beds')}", "beds" in lim and (beds or 0) >= lim["beds"]), (f"{height_m:g} m high, from {lim.get('heightM')} m", "heightM" in lim and height_m >= lim["heightM"]),
                             (f"{sqm:,.0f} sq m, from {lim.get('sqm')} sq m", "sqm" in lim and sqm >= lim["sqm"])) if hit]
    return k, bool(over), f"{k['en']}: " + ("; ".join(over) if over else "below every limit, so no NOC is needed")


async def take_establishment(db: AsyncSession, s: Dict[str, Any], a: FncApplication, e: Optional[EstablishmentIn]) -> FncEstablishment:
    """The establishment's part of an application. Its use follows from its kind."""
    if e is None:
        raise bad_request("Say which establishment this is for.")
    k, needed, why = notified(s, e.kind, e.beds, a.height_m, a.built_up_sqm)
    if not needed:
        raise bad_request(why + ".")
    licence = (e.licence_no or "").strip().upper() or None
    if licence and await db.scalar(select(TrlEstablishment.id).where(TrlEstablishment.tenant_id == a.tenant_id, TrlEstablishment.licence_no == licence)) is None:
        raise bad_request(f"There is no trade licence {licence}. Check the number, or leave it empty if you do not have one yet.")
    a.occupancy = k["occupancy"]
    return FncEstablishment(tenant_id=a.tenant_id, app_no=a.app_no, kind=e.kind, part=e.part.strip(), usage_code=e.usage_code, beds=e.beds, licence_no=licence)


@router.get("/establishments/check")
async def check_establishment(kind: str = Query(...), beds: Optional[int] = Query(None, ge=0), height_m: float = Query(0, alias="heightM", ge=0, le=300), sqm: float = Query(0, ge=0), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    k, needed, why = notified(await settings_of(db, ctx.tenant_id), kind, beds, height_m, sqm)
    return {"needed": needed, "why": why, "occupancy": k["occupancy"]}


@router.get("/establishments/parts")
async def parts_of_property(upin: str = Query(..., min_length=3, max_length=40), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    """What Property Tax has each floor of a property down as, so an establishment names the part it uses. No owner and no tax."""
    P, F = PtxProperty, PtxFloor
    p = await db.scalar(select(P).where(P.tenant_id == ctx.tenant_id, P.upin == upin.strip().upper(), P.status == "ACTIVE"))
    if p is None:
        raise not_found("Property Tax has no property with this number.")
    rows = (await db.execute(select(F).where(F.tenant_id == ctx.tenant_id, F.property_id == p.id, F.is_current.is_(True)).order_by(F.floor_no))).scalars().all()
    return {"upin": p.upin, "address": p.address, "lat": p.latitude, "lng": p.longitude, "floors": max((f.floor_no for f in rows), default=0) + 1,
            "parts": [{"part": ("Ground floor" if f.floor_no == 0 else f"Floor {f.floor_no}" if f.floor_no > 0 else "Basement"), "usageCode": f.usage_code, "sqm": round(float(f.builtup_sqft) * SQM_PER_SQFT, 1)} for f in rows]}


# ------------------------------------------------------------------------------------------------
# Questions to the applicant
# ------------------------------------------------------------------------------------------------

class AskIn(CamelModel):
    question: str = Field(min_length=10, max_length=1000)


@router.post("/applications/{no}/queries", status_code=201)
async def ask(no: str, p: AskIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    if not (await tell_all(db, a, s, ctx))["can"]["ask"]:
        raise conflict("A question can be asked while the application is being decided, one at a time.")
    db.add(FncQuery(tenant_id=ctx.tenant_id, app_no=a.app_no, question=p.question.strip(), asked_by=ctx.name, asked_at=utcnow(), papers_json="[]"))
    add_event(a, ctx.name, "QUESTION", p.question.strip())
    await tell_owner(db, a, "QUESTION", f"The fire cell has a question on {a.app_no}. Your application waits until you answer it on your Fire NOC page.", f"{a.app_no} పై అగ్నిమాపక విభాగానికి ఒక ప్రశ్న ఉంది. మీ పేజీలో సమాధానం ఇచ్చే వరకు దరఖాస్తు ఆగి ఉంటుంది.")
    await db.commit()
    return await tell_all(db, a, s, ctx)


class AnswerIn(CamelModel):
    answer: str = Field(min_length=3, max_length=2000)
    papers: List[str] = Field(default_factory=list, max_length=8)


@router.post("/applications/{no}/queries/answer")
async def answer(no: str, p: AnswerIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    q = (await more_of(db, ctx.tenant_id, [a.app_no]))[a.app_no].question
    if q is None:
        raise conflict("There is no question waiting on this application.")
    q.answer, q.papers_json, q.answered_by, q.answered_at = p.answer.strip(), json.dumps(await need_files(db, ctx.tenant_id, [a.app_no], p.papers)), ctx.name, utcnow()
    add_event(a, ctx.name, "ANSWERED", p.answer.strip())
    await db.commit()
    return await tell_all(db, a, s, ctx)

"""
Who applies and who signs (SRS BPM-FR-004, BPM-FR-007): the city's own records are asked about the owner, the deed, the land number and the layout the
moment an application is sent, the professional's licence is looked up in the register, and the owner signs the undertakings with a code sent to their
phone. A building for sale is told to RERA with its permit, and its registration number is needed before flats are assessed one by one.

The record check never refuses anybody because a name is spelt differently: it says so, and an officer looks. Only a plain "no" stops an application: a
licence that is suspended or has run out, or a plot the city itself holds as security.
"""
import datetime
import hashlib
import json
import secrets
from typing import Any, Dict, List, Literal, Optional, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.integrations import _names_match
from app.api.v1.tpl.check import spot_by_number
from app.api.v1.tpl.layouts import held
from app.core import geo
from app.core.config import settings as app_settings
from app.core.module_kit import bad_request, conflict, local_day, not_found, page, paginate, today, utcnow
from app.core.tpl_calc import document_code
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmDetail, BpmProfessional
from app.db.ptx_models import PtxDeedIntake, PtxParty, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.tpl_land_models import TplPlot
from app.db.tpl_models import TplCase
from app.schemas.auth import CamelModel

from .more import loads, more_of
from .rules import Ctx, add_event, bpm_ctx, get_app, need_staff, next_number, settings_of, tell_all
from .site import PROFESSIONS, rera_why, unsigned, waste_needed

router = APIRouter()
SQYD_PER_SQM = 1.19599
CODE_MINUTES, CODE_TRIES = 10, 5
DESIGNERS, BUILDERS = ("ARCHITECT", "ENGINEER", "STRUCTURAL", "PLANNER"), ("ARCHITECT", "ENGINEER", "STRUCTURAL")


# ------------------------------------------------------------------------------------------------
# The register of professionals
# ------------------------------------------------------------------------------------------------

def pro_state(p: BpmProfessional) -> str:
    return "SUSPENDED" if p.state == "SUSPENDED" else "RAN_OUT" if p.valid_to < today() else "ACTIVE"


def pro_view(p: BpmProfessional) -> Dict[str, Any]:
    return {"licenceNo": p.licence_no, "kind": p.kind, "kindEn": PROFESSIONS.get(p.kind, p.kind), "name": p.name, "firm": p.firm, "mobile": p.mobile, "validTo": p.valid_to, "state": pro_state(p), "note": p.note, "changedBy": p.changed_by}


async def find_pro(db: AsyncSession, tenant_id: str, licence: Optional[str]) -> Optional[BpmProfessional]:
    n = (licence or "").strip().upper()
    return await db.scalar(select(BpmProfessional).where(BpmProfessional.tenant_id == tenant_id, func.upper(BpmProfessional.licence_no) == n)) if n else None


async def register_kept(db: AsyncSession, tenant_id: str) -> bool:
    """A city that has not entered its register yet is not stopped by it."""
    return await db.scalar(select(BpmProfessional.id).where(BpmProfessional.tenant_id == tenant_id).limit(1)) is not None


def pro_problem(p: Optional[BpmProfessional], licence: str, kinds: Sequence[str]) -> Optional[str]:
    if p is None:
        return f"Licence {licence} is not in the city's register"
    state = pro_state(p)
    if state != "ACTIVE":
        return f"The licence of {p.name} ({p.licence_no}) " + ("is suspended" if state == "SUSPENDED" else f"ran out on {p.valid_to:%d %b %Y}")
    return None if p.kind in kinds else f"{p.name} is registered as {PROFESSIONS[p.kind].lower()}, who cannot sign this"


async def need_pro(db: AsyncSession, tenant_id: str, licence: Optional[str], kinds: Sequence[str], name: Optional[str] = None) -> tuple:
    """(licence, name) of someone who may sign. Refuses anyone who may not."""
    if not (licence or "").strip():
        raise bad_request("Give the licence number of the professional who signs.")
    p = await find_pro(db, tenant_id, licence)
    if p is None and not await register_kept(db, tenant_id):
        return licence.strip(), (name or "").strip() or licence.strip()
    problem = pro_problem(p, licence.strip(), kinds)
    if problem:
        raise bad_request(problem + ".")
    return p.licence_no, p.name


class ProfessionalIn(CamelModel):
    licence_no: str = Field(min_length=3, max_length=60)
    kind: Literal["ARCHITECT", "ENGINEER", "STRUCTURAL", "SURVEYOR", "PLANNER", "INSPECTOR"]
    name: str = Field(min_length=2, max_length=150)
    firm: Optional[str] = Field(None, max_length=150)
    mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")
    valid_to: datetime.date


class ProfessionalChange(CamelModel):
    valid_to: Optional[datetime.date] = None
    mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")
    suspended: Optional[bool] = None
    note: Optional[str] = Field(None, max_length=500)


@router.get("/professionals")
async def professionals(search: Optional[str] = Query(None), kind: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx),
                        db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    P, day = BpmProfessional, today()
    base = select(P).where(P.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(P.licence_no.ilike(like), P.name.ilike(like), P.firm.ilike(like), P.mobile.ilike(like)))
    if kind:
        base = base.where(P.kind == kind)
    views = {"ACTIVE": and_(P.state == "ACTIVE", P.valid_to >= day), "RAN_OUT": and_(P.state == "ACTIVE", P.valid_to < day), "SUSPENDED": P.state == "SUSPENDED"}
    counts = {k: (await paginate(db, base.where(v), 0, 1))[1] for k, v in views.items()}
    rows, total = await paginate(db, (base.where(views[state]) if state in views else base).order_by(P.name, P.licence_no), skip, limit)
    return {**page([pro_view(p) for p, in rows], total, skip, limit), "counts": counts, "kinds": [{"code": k, "en": v} for k, v in PROFESSIONS.items()]}


@router.get("/professionals/check")
async def check_professional(licence: str = Query(..., min_length=2, max_length=60), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """An applicant types a licence number and sees whose it is and whether it is good. Nothing else about the person."""
    p = await find_pro(db, ctx.tenant_id, licence)
    if p is None:
        return {"found": False, "known": await register_kept(db, ctx.tenant_id)}
    return {"found": True, "known": True, "name": p.name, "kind": p.kind, "kindEn": PROFESSIONS[p.kind], "state": pro_state(p), "validTo": p.valid_to}


@router.post("/professionals", status_code=201)
async def add_professional(p: ProfessionalIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    if await find_pro(db, ctx.tenant_id, p.licence_no) is not None:
        raise conflict("This licence number is already in the register.")
    if p.valid_to < today():
        raise bad_request("This licence has already run out.")
    row = BpmProfessional(tenant_id=ctx.tenant_id, licence_no=p.licence_no.strip().upper(), kind=p.kind, name=p.name.strip(), firm=(p.firm or "").strip() or None, mobile=p.mobile, valid_to=p.valid_to, changed_by=ctx.name)
    db.add(row)
    await db.commit()
    return pro_view(row)


@router.post("/professionals/change")
async def change_professional(p: ProfessionalChange, licence: str = Query(..., min_length=2, max_length=60), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """Renews a licence, or suspends it and lifts the suspension. What the person signed before stays as it was."""
    need_staff(ctx)
    row = await find_pro(db, ctx.tenant_id, licence)
    if row is None:
        raise not_found("This licence number is not in the register.")
    if p.suspended and not (p.note or "").strip():
        raise bad_request("Write why the licence is suspended.")
    if p.valid_to is not None:
        if p.valid_to < today():
            raise bad_request("Choose a day that is still to come.")
        row.valid_to = p.valid_to
    if p.mobile:
        row.mobile = p.mobile
    if p.suspended is not None:
        row.state, row.note = "SUSPENDED" if p.suspended else "ACTIVE", (p.note or "").strip() or None
    row.changed_by, row.changed_at = ctx.name, utcnow()
    await db.commit()
    return pro_view(row)


# ------------------------------------------------------------------------------------------------
# What the city's own records say
# ------------------------------------------------------------------------------------------------

def _fact(code: str, state: str, text: str, source: str) -> Dict[str, str]:
    """`state`: YES, ASK (an officer looks) or NO."""
    return {"code": code, "state": state, "text": text, "source": source}


async def _layout_fact(db: AsyncSession, tenant_id: str, upin: Optional[str], survey_no: Optional[str], at: Optional[tuple]) -> Dict[str, str]:
    P, C, where = TplPlot, TplCase, "Town Planning"
    plot = (await db.execute(select(P, C).join(C, and_(C.tenant_id == P.tenant_id, C.case_no == P.case_no)).where(P.tenant_id == tenant_id, P.kind == "PLOT", P.upin == upin, C.kind == "LAYOUT", C.state.in_(("WORKS", "FINAL", "DONE"))).limit(1))).first() if upin else None
    if plot is None and at is not None:
        for case in (await db.execute(select(C).where(C.tenant_id == tenant_id, C.kind == "LAYOUT", C.state.in_(("WORKS", "FINAL", "DONE")), C.geometry.isnot(None)))).scalars().all():
            if case.geometry and geo.contains(case.geometry, *at):
                pieces = (await db.execute(select(P).where(P.tenant_id == tenant_id, P.case_no == case.case_no, P.kind == "PLOT"))).scalars().all()
                hit = next((p for p in pieces if p.geometry and geo.contains(p.geometry, *at)), None)
                plot = (hit, case) if hit is not None else None
                break
    if plot is not None:
        p, case = plot
        if held(p):
            return _fact("LAYOUT", "NO", f"Plot {p.plot_no} of {case.title} is held by the city as security until the layout's works are done", where)
        return _fact("LAYOUT", "YES", f"Plot {p.plot_no} of {case.title}, " + (f"approved layout {case.document_no}" if case.state == "DONE" and case.document_no else "a layout with draft approval"), where)
    match = [c for c in (C.upin == upin if upin else None, C.survey_no == survey_no if survey_no else None) if c is not None]
    lrs = await db.scalar(select(C).where(C.tenant_id == tenant_id, C.kind == "LRS", or_(*match)).order_by(C.created_at.desc()).limit(1)) if match else None
    if lrs is not None and lrs.state == "DONE":
        return _fact("LAYOUT", "YES", f"Regularised (LRS), proceedings {lrs.document_no or lrs.case_no}", where)
    if lrs is not None and lrs.state not in ("REFUSED", "WITHDRAWN"):
        return _fact("LAYOUT", "ASK", f"Regularisation (LRS) {lrs.case_no} is not finished yet", where)
    return _fact("LAYOUT", "ASK", "Not found in an approved layout, and not regularised (LRS)", where)


async def facts_for(db: AsyncSession, tenant_id: str, *, land_no: Optional[str], survey_no: Optional[str], name: str, plot_sqm: float, lat: Optional[float], lng: Optional[float], licence: Optional[str], professional: bool) -> Dict[str, Any]:
    """What the records answer about the land and the people: {facts, upin, parcelNo}. It never says who the owner on record is."""
    out: List[Dict[str, str]] = []
    prop, parcel, number = None, None, (land_no or "").strip() or None
    if number is None:
        out.append(_fact("LAND", "ASK", "No property or land number was given, so the owner could not be looked up", "Property Tax"))
    else:
        try:
            spot = await spot_by_number(db, tenant_id, number)
            prop, parcel = (await db.get(PtxProperty, spot.property_id) if spot.property_id else None), spot.parcel_no
            survey_no = survey_no or spot.survey_no
        except HTTPException:  # on record but without a place on the map, or not on record
            prop = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE", func.upper(PtxProperty.upin) == number.upper()))
        if prop is None:
            out.append(_fact("LAND", "ASK", f"{number} is a survey number, which has no owner in the tax register" if survey_no and number else f"{number} was not found in the city's records", "Property Tax"))
    if prop is not None:
        out.append(_fact("LAND", "YES", f"Property {prop.upin}" + (f", land number {parcel}" if parcel else ""), "Property Tax") if parcel else _fact("LAND", "ASK", f"Property {prop.upin} has no land number (ULPIN) yet", "Property Tax"))
        owners = (await db.execute(select(PtxParty.full_name).where(PtxParty.tenant_id == tenant_id, PtxParty.property_id == prop.id, PtxParty.role == "OWNER", PtxParty.is_current.is_(True)))).scalars().all()
        out.append(_fact("OWNER", "YES", "The applicant is the owner on record", "Property Tax") if _names_match([name], list(owners)) else _fact("OWNER", "ASK", "The owner on record has another name. Compare the sale deed", "Property Tax"))
        deed = await db.scalar(select(PtxDeedIntake).where(PtxDeedIntake.tenant_id == tenant_id, PtxDeedIntake.property_id == prop.id, PtxDeedIntake.status != "DISMISSED").order_by(PtxDeedIntake.deed_date.desc()).limit(1))
        if deed is not None:
            buyers = [b.get("fullName") or "" for b in (loads(deed.payload_json, {}).get("buyers") or [])]
            said = f"Deed {deed.deed_no} of {deed.deed_date:%d %b %Y}, {deed.registration_office}"
            out.append(_fact("DEED", "YES", said + ", names the applicant", "Registration office") if _names_match([name], buyers) else _fact("DEED", "ASK", said + ", names someone else as the buyer", "Registration office"))
        have = float(prop.site_area_sqyd or 0) / SQYD_PER_SQM
        if have and abs(have - plot_sqm) / have > 0.1:
            out.append(_fact("AREA", "ASK", f"The tax register has a plot of {have:.0f} sq m, not {plot_sqm:g}", "Property Tax"))
    out.append(await _layout_fact(db, tenant_id, prop.upin if prop is not None else None, (survey_no or "").strip() or None, (lng, lat) if lat is not None and lng is not None else None))
    if (licence or "").strip():
        p = await find_pro(db, tenant_id, licence)
        problem = pro_problem(p, licence.strip(), DESIGNERS)
        out.append(_fact("PROFESSIONAL", "YES", f"{p.name}, {PROFESSIONS[p.kind].lower()}, licence good until {p.valid_to:%d %b %Y}", "City register") if problem is None else
                   _fact("PROFESSIONAL", "NO" if p is not None else "ASK", problem, "City register"))
    elif professional:
        out.append(_fact("PROFESSIONAL", "ASK", "No licensed professional is named", "City register"))
    return {"facts": out, "upin": prop.upin if prop is not None else None, "parcelNo": parcel}


async def _facts_of(db: AsyncSession, a: BpmApplication, d: BpmDetail) -> Dict[str, Any]:
    return await facts_for(db, a.tenant_id, land_no=d.land_no, survey_no=a.survey_no, name=a.applicant_name, plot_sqm=a.plot_sqm, lat=a.lat, lng=a.lng, licence=a.architect_licence, professional=a.route == "SINGLE_WINDOW")


async def look_again(db: AsyncSession, a: BpmApplication, d: Optional[BpmDetail]) -> None:
    """The records as they stand today, put on the application."""
    if d is None:
        return
    got = await _facts_of(db, a, d)
    d.facts_json, d.upin, d.parcel_no, d.checked_at = json.dumps(got["facts"]), got["upin"], got["parcelNo"], utcnow()


class LandIn(CamelModel):
    land_no: Optional[str] = Field(None, max_length=60)


@router.post("/applications/{no}/records")
async def check_records(no: str, p: LandIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """Asks the records again, for example after the owner's name was corrected or a land number was found."""
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    d = (await more_of(db, ctx.tenant_id, [no]))[no].detail
    if d is None:
        raise conflict("This application is from before the records were linked.")
    if (p.land_no or "").strip():
        d.land_no = p.land_no.strip()
    await look_again(db, a, d)
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# The owner's undertakings
# ------------------------------------------------------------------------------------------------

def _hash(a: BpmApplication, code: str) -> str:
    return hashlib.sha256(f"{a.tenant_id}:{a.app_no}:{a.applicant_mobile}:{code}".encode()).hexdigest()


def sign(a: BpmApplication, d: BpmDetail, how: str) -> None:
    d.signed_at, d.signed_by, d.signed_how, d.sign_code, d.sign_until = utcnow(), a.applicant_name, how, None, None
    d.signed_seal = document_code("UNDERTAKING", a.app_no, f"{a.applicant_name}|{d.signed_at:%Y-%m-%d %H:%M:%S}")


class SignIn(CamelModel):
    code: Optional[str] = Field(None, pattern=r"^\d{6}$")
    on_paper: bool = False


@router.post("/applications/{no}/sign/code")
async def send_code(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a = await get_app(db, ctx, no, lock=True)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if not unsigned(x):
        raise conflict("The undertakings are already signed.")
    if not a.applicant_mobile:
        raise bad_request("This application has no mobile number. The owner can sign on paper at the office.")
    if x.detail.sign_until is not None and x.detail.sign_until - utcnow() > datetime.timedelta(minutes=CODE_MINUTES, seconds=-30):
        raise conflict("A code was sent just now. Wait half a minute before asking for another.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    x.detail.sign_code, x.detail.sign_until, x.detail.sign_tries = _hash(a, code), utcnow() + datetime.timedelta(minutes=CODE_MINUTES), 0
    await db.commit()
    out = {"sentTo": f"******{a.applicant_mobile[-4:]}", "minutes": CODE_MINUTES}
    if app_settings.ENVIRONMENT == "development":
        out["devCode"] = code  # no SMS gateway yet: shown on screen in development only
    return out


@router.post("/applications/{no}/sign")
async def sign_undertakings(no: str, p: SignIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    d = x.detail
    if not unsigned(x):
        raise conflict("The undertakings are already signed.")
    if p.on_paper:
        need_staff(ctx)
        sign(a, d, "PAPER")
    else:
        if d.sign_code is None or d.sign_until < utcnow() or d.sign_tries >= CODE_TRIES:
            raise bad_request("This code has run out. Ask for a new one.")
        if not p.code or not secrets.compare_digest(d.sign_code, _hash(a, p.code)):
            d.sign_tries += 1
            await db.commit()
            raise bad_request("That code is not right. Check the message and try again.")
        sign(a, d, "OTP")
    add_event(a, a.applicant_name if not p.on_paper else ctx.name, "SIGNED", "The owner signed the undertakings " + ("with a code sent to their phone" if not p.on_paper else "on paper at the office"))
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# After the permit: RERA and the waste plan
# ------------------------------------------------------------------------------------------------

async def after_permit(db: AsyncSession, a: BpmApplication, s: Dict[str, Any]) -> None:
    """What the city sends on the day a permit is given, however it was given."""
    d = await db.get(BpmDetail, (a.tenant_id, a.app_no))
    if d is None:
        return
    now = utcnow()
    why = rera_why(s, a.building_use, a.plot_sqm, d.homes, d.for_sale)
    if why and d.rera_sent_at is None:  # the stand-in for the state's portal answers at once
        d.rera_sent_at, d.rera_ack = now, f"RERA/{now:%Y}/{await next_number(db, a.tenant_id, 'rera'):05d}"
        add_event(a, "Single window", "RERA_SENT", f"Permit details sent to {s['rera']['authority']} ({why}), acknowledgement {d.rera_ack}. Its registration number is needed before flats are sold")
    waste = loads(d.waste_json, None)
    if waste and not waste.get("sent") and waste_needed(s, a.built_up_sqm):
        d.waste_json = json.dumps({**waste, "sent": True, "sentAt": now.isoformat() + "Z"})
        add_event(a, "Single window", "WASTE_SENT", f"Building waste plan passed to the sanitation wing: about {waste['tonnes']:g} tonnes")


class ReraIn(CamelModel):
    number: str = Field(min_length=6, max_length=60)
    on: datetime.date


@router.post("/applications/{no}/rera")
async def record_rera(no: str, p: ReraIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    d = (await more_of(db, ctx.tenant_id, [no]))[no].detail
    if d is None or d.rera_sent_at is None:
        raise conflict("This building does not need a RERA registration.")
    if d.rera_no is not None:
        raise conflict(f"It is already registered as {d.rera_no}.")
    if p.on > today() or p.on < local_day(a.approved_at):
        raise bad_request("The day of registration has to be between the permit and today.")
    number = p.number.strip().upper()
    if await db.scalar(select(BpmDetail.app_no).where(BpmDetail.tenant_id == ctx.tenant_id, BpmDetail.rera_no == number)):
        raise conflict("This registration number belongs to another building.")
    d.rera_no, d.rera_on = number, p.on
    add_event(a, ctx.name, "RERA_REGISTERED", f"Registered with {s['rera']['authority']} as {number}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def rera_stop(db: AsyncSession, tenant_id: str, permit_no: Optional[str]) -> Optional[str]:
    """Why flats of this building may not be assessed for sale yet (SRS BPM-FR-007). None when they may."""
    if not permit_no:
        return None
    row = (await db.execute(select(BpmApplication, BpmDetail).join(BpmDetail, and_(BpmDetail.tenant_id == BpmApplication.tenant_id, BpmDetail.app_no == BpmApplication.app_no)).where(
        BpmApplication.tenant_id == tenant_id, BpmApplication.permit_no == permit_no))).first()
    if row is None or row[1].rera_sent_at is None or row[1].rera_no is not None:
        return None
    return f"{row[0].project_name} is not registered with RERA yet. Its registration number has to be on permit {permit_no} before flats are sold."



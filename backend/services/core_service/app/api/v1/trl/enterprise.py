"""
Industries, small enterprises, startups, IT offices and home businesses (SRS TRL-FR-020): what each is let off, the officer's look-up of its Udyam or startup number,
and applications of the state's industrial single window (I-27), loaded from its file and answered with a status file. Neither the Udyam portal nor the single window is
linked, so the numbers are looked up by hand and the files are carried by hand. An application with no trader's sign-in is paid for at the counter, or claimed by its applicant.
"""
import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, not_found, page, paginate, today, utcnow
from app.core.trl_calc import due_date, udyam_problem
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlApplication, TrlEstablishment, TrlInspection, TrlRegistration, TrlSuspect, TrlTradeCategory, TrlTradeClass
from app.db.trl_more_models import TrlEnterprise, TrlWindowCase
from app.schemas.trl_more import ClaimApplicationIn, CounterMoneyIn, EnterpriseCheckIn, EnterpriseIn, WindowLoadIn, WindowRow

from .common import TrlContext, audit, get_setting, new_application_no, trl_context

router = APIRouter()
CHECK_TEXT = {"NONE": "No number given", "PENDING": "Not looked up yet", "FOUND": "Found in the register", "NOT_FOUND": "Not found in the register"}
STATUS_TEXT = {"WITH_DESK": "With the licensing section", "RETURNED": "Sent back to the applicant", "PAYMENT_DUE": "Approved, fee to be paid", "ISSUED": "Licence issued", "REJECTED": "Rejected", "WITHDRAWN": "Withdrawn"}


def _years_on(day: datetime.date, years: int) -> datetime.date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def lets_of(rules: Dict, kind: Optional[str], scale: Optional[str], risk: Optional[str], proved: bool) -> Dict[str, Any]:
    """What this enterprise is let off. Nothing without its number, and nothing for a high-risk trade."""
    out = {"ownWord": False, "noVisitYears": 0, "concession": False}
    if not proved or risk == "HIGH":
        return out
    for key in (kind, scale):
        given = (rules.get("lets") or {}).get(key or "") or {}
        out["ownWord"] |= bool(given.get("ownWord"))
        out["concession"] |= bool(given.get("concession"))
        out["noVisitYears"] = max(out["noVisitYears"], int(given.get("noVisitYears") or 0))
    return out


async def read_enterprise(db: AsyncSession, tenant_id: str, given: Optional[EnterpriseIn], udyam_no: Optional[str], risk: Optional[str]) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """(the values to keep, what it is let off), after checking the kind and the shape of its number."""
    if given is None:
        return None, lets_of({}, None, None, risk, False)
    rules = await get_setting(db, tenant_id, "enterprise")
    kind = next((k for k in rules["kinds"] if k["code"] == given.kind), None)
    if kind is None:
        raise bad_request("Choose the kind of enterprise from the list.")
    scale = given.scale if "scale" in kind["asks"] else None
    if "scale" in kind["asks"] and scale is None:
        raise bad_request("Say whether the enterprise is micro, small, medium or large.")
    udyam = (udyam_no or "").strip().upper() or None if "udyam" in kind["asks"] else None
    startup = (given.startup_no or "").strip().upper() or None if "startup" in kind["asks"] else None
    if udyam and scale == "LARGE":
        raise bad_request("A large enterprise has no Udyam number.")
    if udyam and udyam_problem(udyam):
        raise bad_request(udyam_problem(udyam))
    if startup and not re.match(rules["startupPattern"], startup):
        raise bad_request(rules["startupHint"])
    proved = bool(udyam or startup)
    lets = lets_of(rules, given.kind, scale, risk, proved)
    return {"kind": given.kind, "scale": scale, "udyam_no": udyam, "startup_no": startup, "check_state": "PENDING" if proved else "NONE"}, lets


async def enterprise_view(db: AsyncSession, tenant_id: str, *, application_id: Optional[str] = None, establishment_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    X = TrlEnterprise
    x = await db.scalar(select(X).where(X.tenant_id == tenant_id, X.application_id == application_id if application_id else X.establishment_id == establishment_id).limit(1))
    return await _view(db, x) if x else None


async def _view(db: AsyncSession, x: TrlEnterprise) -> Dict[str, Any]:
    rules = await get_setting(db, x.tenant_id, "enterprise")
    names = {k["code"]: k["name"] for k in rules["kinds"] + rules["scales"]}
    return {"id": x.id, "kind": x.kind, "kindName": names.get(x.kind, x.kind), "scale": x.scale, "scaleName": names.get(x.scale or ""), "number": x.udyam_no or x.startup_no,
            "register": "Udyam" if x.udyam_no else "Startup India" if x.startup_no else None, "checkState": x.check_state, "checkText": CHECK_TEXT[x.check_state], "checkedOn": x.checked_on, "note": x.check_note,
            "selfCertified": x.self_certified, "noVisitsUntil": x.no_visits_until}


async def desk_checks(db: AsyncSession, app: TrlApplication) -> List[Dict]:
    """What the desk sees about the enterprise beside the other checks."""
    from .licensing import _check
    x = await db.scalar(select(TrlEnterprise).where(TrlEnterprise.application_id == app.id))
    if x is None or x.check_state == "NONE":
        return []
    v = await _view(db, x)
    state = {"PENDING": "wait", "FOUND": "ok", "NOT_FOUND": "bad"}[x.check_state]
    text = {"PENDING": f"{v['number']}: in the right form. Look it up on the {v['register']} site and record what you find.", "FOUND": f"{v['number']}: found in the {v['register']} register.",
            "NOT_FOUND": f"{v['number']}: not found in the {v['register']} register, so no concession is given."}[x.check_state]
    return [_check(state, f"{v['register']} registration", text)]


@router.get("/enterprises")
async def list_enterprises(state: Optional[str] = Query(None, pattern="^(NONE|PENDING|FOUND|NOT_FOUND)$"), kind: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                           limit: int = Query(20, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The enterprises on record, those whose number is not looked up yet first."""
    ctx.require("enterprise.view")
    X, A, E = TrlEnterprise, TrlApplication, TrlEstablishment
    stmt = select(X, A, E).outerjoin(A, A.id == X.application_id).outerjoin(E, E.id == X.establishment_id).where(X.tenant_id == ctx.tenant_id)
    if state:
        stmt = stmt.where(X.check_state == state)
    if kind:
        stmt = stmt.where(X.kind == kind)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.trade_name.ilike(like), E.name.ilike(like), A.application_no.ilike(like), E.licence_no.ilike(like), X.udyam_no.ilike(like), X.startup_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by((X.check_state != "PENDING"), X.created_at.desc(), X.id), skip, limit)
    waiting = await db.scalar(select(func.count(X.id)).where(X.tenant_id == ctx.tenant_id, X.check_state == "PENDING")) or 0
    rules = await get_setting(db, ctx.tenant_id, "enterprise")
    return {**page([{**await _view(db, x), "name": e.name if e else a.trade_name if a else "", "applicationNo": a.application_no if a else None, "licenceNo": e.licence_no if e else None} for x, a, e in rows], total, skip, limit),
            "waiting": waiting, "kinds": [{"code": k["code"], "name": k["name"]} for k in rules["kinds"]], "canManage": ctx.can("enterprise.manage")}


@router.post("/enterprises/{enterprise_id}/check")
async def record_check(enterprise_id: str, payload: EnterpriseCheckIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """What the officer found on the Udyam or startup site. A number that is not there ends the concession from now on, and routine visits begin."""
    ctx.require("enterprise.manage")
    x = await db.scalar(select(TrlEnterprise).where(TrlEnterprise.tenant_id == ctx.tenant_id, TrlEnterprise.id == enterprise_id).with_for_update())
    if x is None:
        raise not_found("No such enterprise.")
    if x.check_state == "NONE":
        raise conflict("This enterprise gave no number to look up.")
    note = (payload.note or "").strip()
    if not payload.found and len(note) < 5:
        raise bad_request("Say what the site showed. The applicant sees it.")
    x.check_state, x.checked_by, x.checked_on, x.check_note = "FOUND" if payload.found else "NOT_FOUND", ctx.username, today(), note or None
    message = f"{x.udyam_no or x.startup_no} is recorded as found."
    if not payload.found:
        x.no_visits_until = None
        message = f"{x.udyam_no or x.startup_no} is recorded as not found. The fee concession and the years without visits end now."
        app = await db.get(TrlApplication, x.application_id) if x.application_id else None
        est = await db.get(TrlEstablishment, x.establishment_id) if x.establishment_id else None
        if est is not None:
            est.is_msme = False
            from .field import schedule_routine
            for v in (await db.execute(select(TrlInspection).where(TrlInspection.establishment_id == est.id, TrlInspection.status == "DUE", TrlInspection.kind == "ROUTINE"))).scalars().all():
                v.status = "CANCELLED"  # set for after the free years
            await db.flush()
            if est.status == "IN_FORCE":
                risk = await db.scalar(select(TrlTradeCategory.risk).where(TrlTradeCategory.id == est.category_id))
                await schedule_routine(db, est, risk, after=today(), actor=ctx.username)
        elif app is not None and app.status in ("WITH_DESK", "RETURNED", "PAYMENT_DUE") and app.is_msme:
            app.is_msme = False
            message += await _fee_again(db, app)
    audit(db, ctx, "NUMBER_CHECK", "enterprise", x.id, None, {"found": payload.found})
    await db.commit()
    return {"enterprise": await _view(db, x), "message": message}


async def _fee_again(db: AsyncSession, app: TrlApplication) -> str:
    from .licensing import quote_fee, working_of
    cat = await db.get(TrlTradeCategory, app.category_id)
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == app.tenant_id, TrlTradeClass.code == cat.class_code))
    w, schedule = await quote_fee(db, app.tenant_id, kind=app.kind, cls=cls, area=app.area_sqft, width=app.road_width_ft, units=app.units, msme=False, on=app.received_on)
    penalty = await db.scalar(select(TrlSuspect.penalty).where(TrlSuspect.tenant_id == app.tenant_id, TrlSuspect.application_id == app.id)) or 0
    app.fee, app.working_json, app.schedule_id = w["total"] + penalty, dumps(working_of(w)), schedule.id
    return f" The fee is now ₹{int(app.fee):,}."


# ------------------------------------------------------------------------------------------------
# The state's industrial single window (I-27)
# ------------------------------------------------------------------------------------------------

async def window_view(db: AsyncSession, app: TrlApplication) -> Optional[Dict[str, Any]]:
    if app.channel != "SINGLE_WINDOW":
        return None
    c = await db.scalar(select(TrlWindowCase).where(TrlWindowCase.application_id == app.id))
    return {"ref": c.window_ref, "decideBy": c.decide_by, "receivedOn": c.received_on} if c else None


def _why(e: ValidationError) -> str:
    first = e.errors()[0]
    where = ".".join(str(p) for p in first["loc"]) or "row"
    if first["type"] == "missing":
        return f"{where} is missing."
    return f"{where}: {first['msg'].removeprefix('Value error, ')}"


async def _open(db: AsyncSession, ctx: TrlContext, r: WindowRow, days: int) -> TrlApplication:
    from .licensing import add_note, find_property, limit_days_of, quote_fee, registration_kinds, road_from_address, working_of
    cat = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == ctx.tenant_id, func.upper(TrlTradeCategory.code) == r.trade_code.strip().upper(), TrlTradeCategory.is_active.is_(True)))
    if cat is None:
        raise bad_request(f"No trade has the code {r.trade_code}.")
    prop = await find_property(db, ctx.tenant_id, r.property_number)
    if prop is None:
        raise bad_request(f"No property has the number {r.property_number}.")
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == ctx.tenant_id, TrlTradeClass.code == cat.class_code))
    if cls.basis == "PER_UNIT" and r.units < 1:
        raise bad_request(f"Give the number of {cls.unit or 'unit'}s.")
    if cls.basis != "PER_UNIT" and r.area_sqft < 1:
        raise bad_request("Give the area in sq ft.")
    if cls.basis == "AREA_ROAD" and r.road_width_ft <= 0:
        raise bad_request("Give the width of the road in feet.")
    known = await registration_kinds(db, ctx.tenant_id)
    if any(g.kind not in known for g in r.registrations):
        raise bad_request("One of the registrations is of a kind this city does not keep.")
    kinds = (await get_setting(db, ctx.tenant_id, "enterprise"))["kinds"]
    if not any(k["code"] == r.kind for k in kinds):
        raise bad_request(f"The kind {r.kind} is not known. Write {', '.join(k['code'] for k in kinds[:-1])} or {kinds[-1]['code']}.")
    values, lets = await read_enterprise(db, ctx.tenant_id, EnterpriseIn(kind=r.kind, scale=r.scale, startup_no=r.startup_no), r.udyam_no, cat.risk)
    w, schedule = await quote_fee(db, ctx.tenant_id, kind="NEW", cls=cls, area=r.area_sqft, width=r.road_width_ft, units=r.units, msme=lets["concession"])
    now = today()
    app = TrlApplication(tenant_id=ctx.tenant_id, application_no=await new_application_no(db, ctx.tenant_id), kind="NEW", status="WITH_DESK", channel="SINGLE_WINDOW", category_id=cat.id, trade_name=r.trade_name.strip(),
                         applicant_name=r.applicant.strip(), applicant_mobile=r.mobile, ward_id=prop.ward_id, door_no=prop.door_no, road_name=road_from_address(prop), road_width_ft=r.road_width_ft,
                         area_sqft=r.area_sqft if cls.basis != "PER_UNIT" else 0, units=r.units if cls.basis == "PER_UNIT" else 0, ptx_property_id=prop.id, property_upin=prop.upin, tenure=r.tenure,
                         is_msme=lets["concession"], udyam_no=values["udyam_no"], fee=w["total"], working_json=dumps(working_of(w)), schedule_id=schedule.id, received_on=now, submitted_by="single-window")
    db.add(app)
    await db.flush()
    app.due_on = min(due_date(now, await limit_days_of(db, app, cat)), due_date(now, days))
    db.add(TrlEnterprise(tenant_id=ctx.tenant_id, application_id=app.id, **values, no_visits_until=_years_on(now, lets["noVisitYears"]) if lets["noVisitYears"] else None))
    for g in r.registrations:
        db.add(TrlRegistration(tenant_id=ctx.tenant_id, application_id=app.id, kind=g.kind, number=g.number.strip(), valid_to=g.valid_to))
    db.add(TrlWindowCase(tenant_id=ctx.tenant_id, window_ref=r.window_ref.strip(), application_id=app.id, received_on=now, decide_by=due_date(now, days), loaded_by=ctx.username))
    await add_note(db, app, kind="SYSTEM", username="system", label="System", text=f"Received from the state single window, number {r.window_ref.strip()}. A decision is due by {app.due_on:%d %b %Y}.")
    return app


@router.post("/single-window/load")
async def load_window(payload: WindowLoadIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Opens an application for each new row of the state's file. A row already loaded is passed over, and a row that cannot be read says why; the others still go in."""
    ctx.require("enterprise.manage")
    days = int((await get_setting(db, ctx.tenant_id, "singleWindow"))["decideDays"])
    opened, known, problems = [], 0, []
    for i, raw in enumerate(payload.rows, start=1):
        ref = str(raw.get("windowRef") or raw.get("window_ref") or "").strip()
        try:
            r = WindowRow.model_validate(raw)
            if await db.scalar(select(TrlWindowCase.id).where(TrlWindowCase.tenant_id == ctx.tenant_id, TrlWindowCase.window_ref == r.window_ref.strip())):
                known += 1
                continue
            async with db.begin_nested():
                app = await _open(db, ctx, r, days)
            opened.append({"windowRef": r.window_ref, "applicationNo": app.application_no, "decideBy": app.due_on})
        except ValidationError as e:
            problems.append({"row": i, "windowRef": ref, "why": _why(e)})
        except Exception as e:  # noqa: BLE001
            if not hasattr(e, "detail"):
                raise
            problems.append({"row": i, "windowRef": ref, "why": str(e.detail)})
    audit(db, ctx, "WINDOW_LOAD", "single_window", None, None, {"opened": len(opened), "known": known, "problems": len(problems)})
    await db.commit()
    said = [f"{len(opened)} application{'' if len(opened) == 1 else 's'} opened"] + ([f"{known} already here"] if known else []) + ([f"{len(problems)} could not be read"] if problems else [])
    return {"opened": opened, "known": known, "problems": problems, "message": ", ".join(said) + "."}


def _case_row(c: TrlWindowCase, a: TrlApplication) -> Dict[str, Any]:
    return {"windowRef": c.window_ref, "applicationNo": a.application_no, "name": a.trade_name, "applicant": a.applicant_name, "receivedOn": c.received_on, "decideBy": c.decide_by, "status": a.status,
            "statusText": STATUS_TEXT.get(a.status, a.status), "licenceNo": a.licence_no, "late": a.status in ("WITH_DESK", "RETURNED") and c.decide_by < today(), "toSend": c.sent_status != a.status}


@router.get("/single-window")
async def list_window(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The state's applications here, those with a status to send first."""
    ctx.require("enterprise.view")
    C, A = TrlWindowCase, TrlApplication
    fresh = or_(C.sent_status.is_(None), C.sent_status != A.status)
    stmt = select(C, A).join(A, A.id == C.application_id).where(C.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.window_ref.ilike(like), A.application_no.ilike(like), A.trade_name.ilike(like), A.applicant_name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(fresh.desc(), C.decide_by, C.window_ref), skip, limit)
    to_send = await db.scalar(select(func.count(C.id)).select_from(C).join(A, A.id == C.application_id).where(C.tenant_id == ctx.tenant_id, fresh)) or 0
    s, rules = await get_setting(db, ctx.tenant_id, "singleWindow"), await get_setting(db, ctx.tenant_id, "enterprise")
    return {**page([_case_row(c, a) for c, a in rows], total, skip, limit), "toSend": to_send, "name": s["name"], "decideDays": s["decideDays"], "canManage": ctx.can("enterprise.manage"),
            "kinds": [{"code": k["code"], "name": k["name"]} for k in rules["kinds"]], "scales": rules["scales"]}


@router.post("/single-window/status")
async def status_file(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The rows whose status changed since the last file, for the state's portal; they are marked as sent."""
    ctx.require("enterprise.manage")
    C, A = TrlWindowCase, TrlApplication
    rows = (await db.execute(select(C, A).join(A, A.id == C.application_id).where(C.tenant_id == ctx.tenant_id, or_(C.sent_status.is_(None), C.sent_status != A.status)).order_by(C.window_ref))).all()
    if not rows:
        raise conflict("Nothing has changed since the last status file.")
    out = [_case_row(c, a) for c, a in rows]
    for c, a in rows:
        c.sent_status, c.sent_at = a.status, utcnow()
    audit(db, ctx, "WINDOW_STATUS", "single_window", None, None, {"rows": len(rows)})
    await db.commit()
    return {"rows": out, "message": f"{len(out)} status row{'' if len(out) == 1 else 's'} for the state's portal."}


# ------------------------------------------------------------------------------------------------
# Applications with no sign-in behind them
# ------------------------------------------------------------------------------------------------

@router.post("/applications/{application_no}/pay-at-counter")
async def pay_at_counter(application_no: str, payload: CounterMoneyIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Takes an approved application's fee at the licensing counter, and issues the licence. Cash goes into the officer's day-end close."""
    ctx.require("counter.collect")
    if payload.mode not in await get_setting(db, ctx.tenant_id, "counter.modes"):
        raise bad_request("The counter does not take that way of paying.")
    from .applications import find_application
    from .licensing import application_detail, issue_on_payment
    app = await find_application(db, ctx.tenant_id, application_no, lock=True)
    result = await issue_on_payment(db, app, actor=ctx.username, mode=payload.mode, idempotency_key=payload.idempotency_key, channel="COUNTER")
    audit(db, ctx, "PAY", "application", app.id, None, result)
    await db.commit()
    return {**result, "application": await application_detail(db, app), "message": f"Paid. Licence {result['licenceNo']} is issued, receipt {result['receiptNo']}."}


@router.post("/portal/applications/claim", status_code=201)
async def claim_application(payload: ClaimApplicationIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Lists an application that came through the state's portal under the applicant's own sign-in, once the mobile matches."""
    ctx.require("portal.use")
    app = await db.scalar(select(TrlApplication).where(TrlApplication.tenant_id == ctx.tenant_id, func.upper(TrlApplication.application_no) == payload.application_no.strip().upper(),
                                                       TrlApplication.channel == "SINGLE_WINDOW").with_for_update())
    if app is None or app.applicant_mobile != payload.mobile or app.submitted_by not in ("single-window", ctx.username):
        raise not_found("We could not match that application number and mobile. Check both, or ask at the licensing counter.")
    app.submitted_by = ctx.username
    audit(db, ctx, "CLAIM", "application", app.id, None, {"no": app.application_no})
    await db.commit()
    return {"applicationNo": app.application_no, "name": app.trade_name, "message": f"{app.trade_name} is now listed under your applications."}

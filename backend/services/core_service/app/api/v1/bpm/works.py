"""
From the permit to living in the building: the mortgage (SRS BPM-FR-009), completion notices with as-built drawings and safety certificates, the inspection
that measures what was built, and certificates for the whole building (BPM-FR-015) or a finished part of it (BPM-FR-016). Also the labour cess sent on.
"""
import datetime
import json
import secrets
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.ptx.occupancy import receive_certificate
from app.core.module_kit import bad_request, conflict, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.core.tpl_calc import inr
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmCessItem, BpmCessRemit, BpmCompletion, BpmLedger, BpmMortgage
from app.db.fin_models import FinPayment, FinPaymentItem
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .more import More, loads, more_of
from .money import impose_penalty
from .nocs import ask_final_fire
from .rain import ask_inspection
from .rules import Ctx, add_event, bpm_ctx, certificate_waits, completion_view, describe, get_app, iso, mortgage_view, need_staff, need_visitor, needs_fire, next_number, rupees, settings_of, tell_all
from .site import green_checks
from .visits import SpotIn, apart, record_visit

router = APIRouter()


# ------------------------------------------------------------------------------------------------
# The mortgage
# ------------------------------------------------------------------------------------------------

class MortgageIn(CamelModel):
    area_sqm: float = Field(gt=0, le=5_000_000)
    where: str = Field(min_length=3, max_length=200)
    deed_no: str = Field(min_length=3, max_length=60)
    deed_date: datetime.date
    office: str = Field(min_length=3, max_length=150)
    file: Optional[str] = None


class MortgageCheckIn(CamelModel):
    ok: bool
    remark: Optional[str] = Field(None, max_length=500)


@router.post("/applications/{no}/mortgage")
async def give_mortgage(no: str, p: MortgageIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """The registered deed that mortgages part of the building to the city. The owner gives it and an officer checks it; an officer's own entry needs no check."""
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    view = mortgage_view(a, s, x)
    if view is None or view["state"] not in ("DUE", "SENT_BACK"):
        raise conflict("No mortgage deed is waited for on this application.")
    if p.area_sqm + 0.05 < view["neededSqm"]:
        raise bad_request(f"At least {view['neededSqm']:g} sq m has to be mortgaged ({view['pct']:g}% of the built-up area).")
    if p.area_sqm > a.built_up_sqm:
        raise bad_request("The mortgaged area cannot be bigger than the building.")
    if p.deed_date > today():
        raise bad_request("The deed's date has not come yet.")
    m = x.mortgage or BpmMortgage(tenant_id=ctx.tenant_id, app_no=no, needed_sqm=view["neededSqm"])
    m.area_sqm, m.where_text, m.deed_no, m.deed_date, m.office = p.area_sqm, p.where.strip(), p.deed_no.strip(), p.deed_date, p.office.strip()
    m.paper = (await need_files(db, ctx.tenant_id, no, [p.file]) or [None])[0]
    m.state, m.given_by, m.given_at, m.remark = "GIVEN", ctx.name, utcnow(), None
    if ctx.staff:
        m.state, m.checked_by, m.checked_at = "REGISTERED", ctx.name, utcnow()
    db.add(m)
    add_event(a, ctx.name, "MORTGAGE", f"{m.area_sqm:g} sq m ({m.where_text}) mortgaged to the city, deed {m.deed_no} of {m.deed_date:%d %b %Y}" + ("" if ctx.staff else ", to be checked"))
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/mortgage/check")
async def check_mortgage(no: str, p: MortgageCheckIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    m = (await more_of(db, ctx.tenant_id, [no]))[no].mortgage
    if m is None or m.state != "GIVEN":
        raise conflict("No deed is waiting to be checked.")
    if not p.ok and not (p.remark or "").strip():
        raise bad_request("Write what is wrong with the deed.")
    m.state, m.checked_by, m.checked_at, m.remark = "REGISTERED" if p.ok else "SENT_BACK", ctx.name, utcnow(), (p.remark or "").strip() or None
    add_event(a, ctx.name, "MORTGAGE_CHECKED", f"Mortgage deed {m.deed_no} is in order. Work can start" if p.ok else f"Mortgage deed {m.deed_no} sent back: {m.remark}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# The completion notice
# ------------------------------------------------------------------------------------------------

class UnitIn(CamelModel):
    floor_no: int = Field(ge=-10, le=120)
    name: str = Field(min_length=1, max_length=80)
    use: str = Field(max_length=40)
    area_sqm: float = Field(gt=0, le=1_000_000)


class PaperIn(CamelModel):
    code: str = Field(max_length=30)
    by: str = Field(min_length=2, max_length=150)
    ref: str = Field(min_length=2, max_length=80)
    file: Optional[str] = None


class CompletionIn(CamelModel):
    kind: Literal["FULL", "PART"]
    part_name: Optional[str] = Field(None, max_length=150)
    height_m: float = Field(gt=0, le=300)
    units: List[UnitIn] = Field(min_length=1, max_length=500)
    papers: List[PaperIn] = Field(default_factory=list, max_length=20)


def papers_needed(s: Dict[str, Any], height_m: float) -> List[Dict[str, Any]]:
    return [p for p in s["completion"]["papers"] if height_m >= float(p.get("fromHeightM") or 0)]


@router.get("/applications/{no}/completion")
async def completion_form(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """What a completion notice has to carry, and what earlier certificates already cover."""
    a, s = await get_app(db, ctx, no), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    done = [u for c in x.completions if c.state == "ISSUED" for u in loads(c.units_json, [])]
    return {"papers": [{**p, "needed": a.height_m >= float(p.get("fromHeightM") or 0)} for p in s["completion"]["papers"]], "uses": s["uses"], "alreadyCertified": done, "certifiedSqm": round(sum(u["areaSqm"] for u in done), 2),
            "fireNoc": needs_fire(a), "days": s["completion"]["days"], "builtUpSqm": a.built_up_sqm, "heightM": a.height_m, "floors": a.floors, "cellars": a.cellars}


@router.post("/applications/{no}/completion", status_code=201)
async def give_notice(no: str, p: CompletionIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if p.kind not in describe(a, s, ctx, x)["can"]["complete"]:
        raise conflict("A completion notice is already being worked on." if x.notice else "Every stage has to be checked first." if a.status == "CONSTRUCTION" else "This building is not under construction.")
    part = (p.part_name or "").strip() or None
    if p.kind == "PART" and part is None:
        raise bad_request("Say which part is finished, for example Block A or floors 0 to 2.")
    uses = {u["code"] for u in s["uses"]}
    if any(u.use not in uses for u in p.units):
        raise bad_request("One of the units has a use that is not on the city's list.")
    seen = {(u["floorNo"], u["name"].strip().lower()) for c in x.completions if c.state == "ISSUED" for u in loads(c.units_json, [])}
    for u in p.units:
        key = (u.floor_no, u.name.strip().lower())
        if key in seen:
            raise bad_request(f"{u.name} on floor {u.floor_no} is on the list twice, or already has a certificate.")
        seen.add(key)
    given = {q.code: q for q in p.papers}
    papers = []
    for need in papers_needed(s, max(p.height_m, a.height_m)):
        q = given.get(need["code"])
        if q is None or (need.get("file") and not q.file):
            raise bad_request(f"{need['en']}: " + ("attach it." if q is not None else "it is missing."))
        papers.append({"code": q.code, "by": q.by.strip(), "ref": q.ref.strip(), "file": (await need_files(db, ctx.tenant_id, no, [q.file]) or [None])[0]})
    now = utcnow()
    c = BpmCompletion(tenant_id=ctx.tenant_id, app_no=no, kind=p.kind, part_name=part if p.kind == "PART" else None, units_json=json.dumps([{"floorNo": u.floor_no, "name": u.name.strip(), "use": u.use, "areaSqm": u.area_sqm} for u in p.units]),
                      papers_json=json.dumps(papers), declared_sqm=round(sum(u.area_sqm for u in p.units), 2), height_m=p.height_m, notice_by=ctx.name, notice_at=now, due_at=now + datetime.timedelta(days=int(s["completion"]["days"])), state="NOTICE")
    db.add(c)
    await db.flush()
    add_event(a, ctx.name, "COMPLETION_NOTICE", f"{'The building' if p.kind == 'FULL' else part} is finished: {c.declared_sqm:g} sq m in {len(p.units)} unit{'' if len(p.units) == 1 else 's'}. Certificate due by {c.due_at:%d %b %Y}")
    if needs_fire(a):
        await ask_final_fire(db, a, s, c)
    if p.kind == "FULL" and ask_inspection(x.rain, s):
        add_event(a, ctx.name, "RAIN_READY", f"Rainwater structure to be inspected with the building, by {x.rain.due_at:%d %b %Y}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# The inspection: what was built against what was allowed
# ------------------------------------------------------------------------------------------------

class InspectIn(CamelModel):
    built_up_sqm: float = Field(gt=0, le=5_000_000)
    height_m: float = Field(gt=0, le=300)
    front_m: float = Field(ge=0, le=200)
    rear_m: float = Field(ge=0, le=200)
    side_m: float = Field(ge=0, le=200)
    checks: Dict[str, bool]
    photos: List[str] = Field(default_factory=list, max_length=10)
    spot: Optional[SpotIn] = None
    remark: Optional[str] = Field(None, max_length=1000)
    conditions: Optional[str] = Field(None, max_length=1000)


def deviations(s: Dict[str, Any], a: BpmApplication, before_sqm: float, m: InspectIn) -> List[Dict[str, Any]]:
    """Each measure against the permit: within tolerance, to be charged, or beyond what a charge can put right (BPM-B15, up to 10%)."""
    rule = s["deviation"]
    tolerance, limit = float(rule["tolerancePct"]), float(rule.get("compoundMaxPct", 10))
    out = []

    def row(code: str, en: str, approved: float, measured: float, pct: float, charge: Any) -> None:
        pct = round(pct, 1)
        state = "OK" if pct <= tolerance else "CHARGE" if pct <= limit else "BEYOND"
        out.append({"code": code, "en": en, "approved": approved, "measured": measured, "pct": pct, "state": state, "charge": int(rupees(charge)) if state == "CHARGE" else 0})

    total = round(before_sqm + m.built_up_sqm, 2)
    row("AREA", "Built-up area" + (", with the parts certified before" if before_sqm else ""), a.built_up_sqm, total, max(0.0, (total - a.built_up_sqm) / a.built_up_sqm * 100),
        Decimal(str(max(0.0, total - a.built_up_sqm * (1 + tolerance / 100)))) * Decimal(str(rule["compoundingPerSqm"])))
    row("HEIGHT", "Height", a.height_m, m.height_m, max(0.0, (m.height_m - a.height_m) / a.height_m * 100), Decimal(str(max(0.0, m.height_m - a.height_m))) * Decimal(str(rule.get("heightPerM", 0))))
    for code, en, approved, measured in (("FRONT", "Front setback", a.setback_front_m, m.front_m), ("REAR", "Rear setback", a.setback_rear_m, m.rear_m), ("SIDE", "Side setbacks", a.setback_side_m, m.side_m)):
        row(code, en, approved, measured, max(0.0, (approved - measured) / approved * 100) if approved else 0.0, rule.get("setbackPerSide", 0))
    return out


@router.post("/applications/{no}/completion/inspect")
async def inspect(no: str, p: InspectIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    from .replies import refer
    need_visitor(ctx)
    a, s = await get_app(db, ctx, no, lock=True, visit=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    c = x.notice
    if c is None or a.status != "CONSTRUCTION":
        raise conflict("No completion notice is waiting for an inspection.")
    points = s["completion"]["checks"] + green_checks(s, x)
    wanted = [k["code"] for k in points]
    if any(k not in p.checks for k in wanted):
        raise bad_request("Answer every point of the checklist.")
    v, far = await record_visit(db, ctx, a, s, x, "FINISHED", p.spot, p.photos, facts={"builtUpSqm": p.built_up_sqm, "heightM": p.height_m}, ref=c.id)
    if far and not (p.remark or "").strip():
        raise bad_request(f"You are {apart(v.away_m)} from the building. Go closer, or write why it is recorded from here.")
    before = sum((loads(d.measured_json, {}) or {}).get("builtUpSqm", 0) for d in x.completions if d.state == "ISSUED")
    rows = deviations(s, a, before, p)
    missing = [k["en"] for k in points if not p.checks[k["code"]]]
    beyond = [r for r in rows if r["state"] == "BEYOND"]
    # extra area charged at a stage inspection or an earlier certificate is not charged a second time
    stage = sum(Decimal(str(y.get("penalty") or 0)) for y in loads(a.stages_json, []))
    earlier = stage + sum((money(d.charge) for d in x.completions), Decimal("0"))
    charge = max(Decimal("0"), money(sum(r["charge"] for r in rows)) - earlier) if not beyond else Decimal("0")
    c.inspected_by, c.inspected_at, c.remark = ctx.name, utcnow(), (p.remark or "").strip() or None
    c.measured_json = json.dumps({"builtUpSqm": p.built_up_sqm, "heightM": p.height_m, "frontM": p.front_m, "rearM": p.rear_m, "sideM": p.side_m})
    c.checks_json, c.photos_json, c.deviations_json = json.dumps({k: bool(p.checks[k]) for k in wanted}), json.dumps(await need_files(db, ctx.tenant_id, no, p.photos)), json.dumps(rows)
    c.conditions, c.state = (p.conditions or "").strip() or None, "FIX" if missing or beyond else "READY"
    if c.kind == "PART" and c.state == "READY" and not c.conditions:
        raise bad_request("Write what keeps people in the finished part safe while the rest is being built.")
    if charge > 0:
        await impose_penalty(db, a, ctx.username, charge, "Built more than the plan, found at the final inspection")
        c.charge = money(c.charge) + charge
    found = [f"{r['en']} {r['pct']:g}% off" for r in rows if r["state"] != "OK"] + [f"not in order: {m}" for m in missing]
    add_event(a, ctx.name, "FINISHED_CHECKED", ("Built as on the plan" if not found else "; ".join(found).capitalize()) + (f". Charge {inr(charge)}" if charge > 0 else ""))
    if beyond and c.planning_case is None:
        c.planning_case = await refer(db, a, ctx.name, "Built beyond the permit: " + ", ".join(f"{r['en'].lower()} {r['measured']:g} against {r['approved']:g}" for r in beyond))
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def issue(db: AsyncSession, ctx: Ctx, a: BpmApplication, s: Dict[str, Any], x: More) -> str:
    """The certificate: for the whole building it also ends the mortgage; for a part the works go on. Property Tax gets the units (I-03). Returns its intake."""
    from app.api.v1.tpl.tdr import rights_waiting
    c = x.notice
    waits = certificate_waits(a, s, x)
    if c is None or waits:
        raise conflict(". ".join(waits) + "." if waits else "The owner has to give a completion notice first.")
    rights = await rights_waiting(db, ctx.tenant_id, a.app_no)
    if rights:
        raise conflict(rights)
    now, whole = utcnow(), c.kind == "FULL"
    word = "OC" if whole else "POC"
    c.certificate_no = f"{ctx.tenant_id}/{word}/{now:%Y}/{await next_number(db, ctx.tenant_id, word.lower()):05d}"
    c.verify_code, c.issued_by, c.issued_at, c.state = secrets.token_hex(5).upper(), ctx.name, now, "ISSUED"
    if whole:
        a.oc_no, a.oc_issued_at, a.status = c.certificate_no, now, "OC_ISSUED"
        m = x.mortgage
        if m is not None and m.state != "RELEASED":
            m.state, m.released_at, m.release_no = "RELEASED", now, f"{ctx.tenant_id}/BMR/{now:%Y}/{await next_number(db, ctx.tenant_id, 'release'):05d}"
            add_event(a, ctx.name, "MORTGAGE_RELEASED", f"The {m.area_sqm:g} sq m mortgaged to the city are free again, {m.release_no}")
    add_event(a, ctx.name, "OC_ISSUED" if whole else "PART_OC_ISSUED", f"{'Occupancy certificate' if whole else f'Certificate for {c.part_name}'} {c.certificate_no} issued" + ("" if whole else ". The rest of the works go on"))
    later = any(d.state == "ISSUED" and d.id != c.id for d in x.completions)
    measured = loads(c.measured_json, {})
    return (await receive_certificate(db, a, {"certificateNo": c.certificate_no, "issuedAt": iso(now), "builtUpSqm": measured["builtUpSqm"], "units": loads(c.units_json, []), "partName": c.part_name, "later": later})).id


@router.get("/completions")
async def completions(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """Finished buildings waiting for a certificate, the one due first on top, and certificates given."""
    need_visitor(ctx)
    C, A = BpmCompletion, BpmApplication
    base = select(C, A).join(A, A.app_no == C.app_no).where(C.tenant_id == ctx.tenant_id, A.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(C.app_no.ilike(like), C.certificate_no.ilike(like), C.part_name.ilike(like), A.project_name.ilike(like), A.permit_no.ilike(like), A.applicant_name.ilike(like)))
    open_ = base.where(C.state != "ISSUED", A.status == "CONSTRUCTION")
    counts = {"OPEN": (await paginate(db, open_, 0, 1))[1], "LATE": (await paginate(db, open_.where(C.due_at < utcnow()), 0, 1))[1], "ISSUED": (await paginate(db, base.where(C.state == "ISSUED"), 0, 1))[1]}
    stmt = base.where(C.state == "ISSUED").order_by(C.issued_at.desc()) if state == "ISSUED" else open_.order_by(C.due_at)
    rows, total = await paginate(db, stmt, skip, limit)
    s, more = await settings_of(db, ctx.tenant_id), await more_of(db, ctx.tenant_id, [a.app_no for _, a in rows])
    return {**page([{**completion_view(c, a, s, more[a.app_no]), "appNo": a.app_no, "projectName": a.project_name, "address": a.address, "wardNo": a.ward_no, "applicantName": a.applicant_name,
                     "waits": certificate_waits(a, s, more[a.app_no]) if c.state != "ISSUED" else []} for c, a in rows], total, skip, limit), "counts": counts}


# ------------------------------------------------------------------------------------------------
# Labour cess: collected for the welfare board, sent on through Finance
# ------------------------------------------------------------------------------------------------

async def cess_sent(db: AsyncSession, a: BpmApplication) -> bool:
    return await db.scalar(select(BpmCessItem.remit_id).where(BpmCessItem.tenant_id == a.tenant_id, BpmCessItem.app_no == a.app_no)) is not None


async def _cess_waiting(db: AsyncSession, tenant_id: str, upto: datetime.date) -> List[Any]:
    """[(application, amount, day it was collected)] not sent yet: a revised plan can add to what was sent before. A refund that is asked for or given keeps its cess back."""
    from app.db.bpm_work_models import BpmRefund
    L, held = BpmLedger, select(BpmRefund.ref_no).where(BpmRefund.tenant_id == tenant_id, BpmRefund.state.in_(("ASKED", "APPROVED")), ~BpmRefund.parts_json.contains("TREE_DEPOSIT"))
    sent: Dict[str, Decimal] = {}
    for key, amount in (await db.execute(select(BpmCessItem.app_no, BpmCessItem.amount).where(BpmCessItem.tenant_id == tenant_id))).all():
        no = key.split("/")[0]
        sent[no] = sent.get(no, Decimal("0")) + money(amount)
    rows = (await db.execute(select(L.ref_no, func.sum(L.amount), func.min(L.entry_date), func.max(L.entry_date)).where(
        L.tenant_id == tenant_id, L.component == "LABOUR_CESS", L.txn_type == "PAYMENT", L.entry_date <= upto, L.ref_no.notin_(held)).group_by(L.ref_no).order_by(func.min(L.entry_date)))).all()
    left = [(no, -money(total) - sent.get(no, Decimal("0")), last if no in sent else first) for no, total, first, last in rows]
    return [row for row in left if row[1] > 0]


class CessIn(CamelModel):
    upto: datetime.date


@router.get("/cess")
async def cess(skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), search: Optional[str] = Query(None), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """Cess collected and not sent yet, and what was sent before with whether Finance has paid it."""
    need_staff(ctx)
    s, waiting = await settings_of(db, ctx.tenant_id), await _cess_waiting(db, ctx.tenant_id, today())
    oldest = min((day for *_, day in waiting), default=None)
    stmt = select(BpmCessRemit).where(BpmCessRemit.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(BpmCessRemit.remit_no.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(BpmCessRemit.created_at.desc()), skip, limit)
    paid = {i.ref_id: i for i, in (await db.execute(select(FinPaymentItem).join(FinPayment, FinPayment.id == FinPaymentItem.payment_id).where(
        FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "LABCESS", FinPaymentItem.ref_id.in_([r.id for r, in rows] or [""]), FinPaymentItem.status.in_(("PENDING", "PAID")))))}
    return {**page([{"remitNo": r.remit_no, "upto": r.upto, "amount": r.amount, "permits": r.permits, "createdBy": r.created_by, "createdAt": iso(r.created_at),
                     "state": "PAID" if r.id in paid and paid[r.id].status == "PAID" else "ORDERED" if r.id in paid else "WITH_FINANCE", "paidOn": paid[r.id].paid_on if r.id in paid else None, "utr": paid[r.id].utr if r.id in paid else None} for r, in rows], total, skip, limit),
            "waiting": {"amount": money(sum((v for _, v, _ in waiting), Decimal("0"))), "permits": len(waiting), "oldest": oldest, "sendBy": oldest + datetime.timedelta(days=int(s["cess"]["sendWithinDays"])) if oldest else None},
            "payee": s["cess"]["payee"], "source": s["cess"].get("source")}


@router.post("/cess", status_code=201)
async def send_cess(p: CessIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    if p.upto > today():
        raise bad_request("Choose a day that has already come.")
    await next_number(db, ctx.tenant_id, "cess-lock")  # two officers sending at once take turns
    await db.flush()
    waiting = await _cess_waiting(db, ctx.tenant_id, p.upto)
    if not waiting:
        raise conflict("No cess is waiting to be sent up to this day.")
    r = BpmCessRemit(tenant_id=ctx.tenant_id, remit_no=f"{ctx.tenant_id}/LWC/{utcnow():%Y}/{await next_number(db, ctx.tenant_id, 'cess'):05d}", upto=p.upto, amount=money(sum((v for _, v, _ in waiting), Decimal("0"))), permits=len(waiting), created_by=ctx.name)
    db.add(r)
    await db.flush()
    for no, amount, _ in waiting:
        before = await db.scalar(select(func.count()).select_from(BpmCessItem).where(BpmCessItem.tenant_id == ctx.tenant_id, or_(BpmCessItem.app_no == no, BpmCessItem.app_no.like(f"{no}/%"))))
        db.add(BpmCessItem(tenant_id=ctx.tenant_id, app_no=f"{no}/{before + 1}" if before else no, remit_id=r.id, amount=amount))
    await db.commit()
    return {"remitNo": r.remit_no, "amount": r.amount, "message": f"{inr(r.amount)} from {len(waiting)} permit{'' if len(waiting) == 1 else 's'} is with Finance to be paid to the welfare board."}

"""
Changes to a permit that was given (SRS BPM-FR-014): a revised plan, checked against the same rules as the first; more time; a new owner. Each is paid for,
decided by the office within its days, and kept beside the permit with what it was before. The permit keeps its number; its seal follows what it says now.
"""
import datetime
import json
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.tpl.link import plan_at, remember
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, utcnow
from app.core.ptx_calc import money
from app.core.tpl_calc import inr
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmChange
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .drawings import attach, drawing_for, drawn_rows, fill
from .files import need_files
from .more import More, loads, more_of
from .people import look_again
from .rules import Ctx, add_event, bpm_ctx, describe, fees_for, get_app, iso, need_staff, next_number, nocs_for, on_plan, plan_check, route_for, settings_of, tell_all
from .site import change_view, with_detail

router = APIRouter()
WORDS = {"REVISE": "Revised plan", "EXTEND": "More time", "TRANSFER": "New owner"}
PLAN = {"height_m": "heightM", "floors": "floors", "cellars": "cellars", "built_up_sqm": "builtUpSqm", "ground_cover_sqm": "groundCoverSqm", "setback_front_m": "setbackFrontM", "setback_rear_m": "setbackRearM",
        "setback_side_m": "setbackSideM", "parking_slots": "parkingSlots"}


class PlanIn(CamelModel):
    height_m: float = Field(gt=0, le=300)
    floors: int = Field(ge=1, le=120)
    cellars: int = Field(0, ge=0, le=10)
    built_up_sqm: float = Field(gt=0, le=5_000_000)
    ground_cover_sqm: float = Field(gt=0, le=1_000_000)
    setback_front_m: float = Field(ge=0, le=200)
    setback_rear_m: float = Field(ge=0, le=200)
    setback_side_m: float = Field(ge=0, le=200)
    parking_slots: int = Field(0, ge=0, le=100_000)
    drawing_id: Optional[str] = Field(None, max_length=36)  # the new plan as a drawing: what is measured on it counts


class OwnerIn(CamelModel):
    name: str = Field(min_length=2, max_length=150)
    mobile: str = Field(pattern=r"^[6-9]\d{9}$")
    login: Optional[str] = Field(None, max_length=150)  # the new owner's own sign-in, so the application moves to them


class PaperIn(CamelModel):
    code: str = Field(max_length=30)
    file: str = Field(max_length=60)


class ChangeIn(CamelModel):
    kind: Literal["REVISE", "EXTEND", "TRANSFER"]
    reason: str = Field(min_length=5, max_length=1000)
    plan: Optional[PlanIn] = None
    owner: Optional[OwnerIn] = None
    papers: List[PaperIn] = Field(default_factory=list, max_length=10)


class DecideIn(CamelModel):
    ok: bool
    remark: Optional[str] = Field(None, max_length=1000)


async def _work_out(db: AsyncSession, ctx: Ctx, a: BpmApplication, s: Dict[str, Any], x: More, p: ChangeIn) -> Dict[str, Any]:
    """What is asked, what it was, the checks and the fee. Raises where it cannot be asked at all."""
    rule = s["changes"]
    fee: List[Dict[str, Any]] = []
    out: Dict[str, Any] = {"wants": {}, "before": {}, "checks": [], "nocs": [], "fee": fee, "plan": None, "drawing": None}
    if p.kind == "REVISE":
        if p.plan is None:
            raise bad_request("Give the new plan.")
        drawing = out["drawing"] = await drawing_for(db, ctx, p.plan.drawing_id, a.app_no)
        fill(p.plan, drawing)
        new = p.plan.model_dump(exclude={"drawing_id"})
        if new["ground_cover_sqm"] > a.plot_sqm:
            raise bad_request("The footprint cannot be bigger than the plot.")
        if new["built_up_sqm"] < new["ground_cover_sqm"]:
            raise bad_request("The built-up area cannot be smaller than the footprint.")
        out["before"], out["wants"] = {v: getattr(a, k) for k, v in PLAN.items()}, {v: new[k] for k, v in PLAN.items()}
        if out["before"] == out["wants"]:
            raise bad_request("Nothing in the plan is different.")
        order = ["EXEMPT", "INSTANT", "SINGLE_WINDOW"]
        route = route_for(s, a.plot_sqm, new["height_m"], a.building_use)[0]
        if order.index(route) > order.index(a.route):
            raise bad_request("A building this tall is approved in another way than this permit was. Send a new application for it.")
        old, b = with_detail(a, x), with_detail(a, x, **new)
        plan = await plan_at(db, a.tenant_id, a.lat, a.lng, use=a.building_use, height_m=b.height_m)
        site, rows, _ = on_plan(s, b, plan)
        out["checks"], out["plan"] = plan_check(s, site) + rows + drawn_rows(s, drawing, a.building_use, b.ground_water_m3), plan
        bigger = b.height_m > a.height_m or b.built_up_sqm > a.built_up_sqm
        had = {n["code"] for n in loads(a.nocs_json, [])}
        out["nocs"] = [n for n in nocs_for(s, site, plan) if n["code"] not in had or bigger]
        fee.append({"code": "REVISION", "en": "Fee for a revised plan", "amount": rule["reviseFlat"], "basis": "Flat"})
        paid = {f["code"]: f["amount"] for f in fees_for(s, a.route, old)[1]}
        for f in fees_for(s, a.route, b)[1]:
            more = f["amount"] - paid.get(f["code"], 0)
            if more > 0:
                fee.append({"code": f["code"], "en": f["en"], "amount": more, "basis": f"Rs {f['amount']:,} on the new plan, Rs {paid.get(f['code'], 0):,} on the old one"})
    elif p.kind == "EXTEND":
        ext = rule["extend"]
        until = a.valid_until + datetime.timedelta(days=365 * int(ext["years"]))
        out["before"], out["wants"] = {"validUntil": iso(a.valid_until)}, {"validUntil": iso(until), "years": ext["years"]}
        base = next((f["amount"] for f in fees_for(s, a.route, with_detail(a, x))[1] if f["code"] == "PERMIT"), 0)
        amount = int(money(Decimal(base) * Decimal(str(ext["pctOfPermitFee"])) / 100).to_integral_value())
        if amount > 0:
            fee.append({"code": "EXTENSION", "en": "Fee for more time", "amount": amount, "basis": f"{ext['pctOfPermitFee']:g}% of the permit fee of Rs {base:,}"})
    else:
        if p.owner is None:
            raise bad_request("Give the new owner's name and mobile number.")
        out["before"], out["wants"] = {"name": a.applicant_name, "mobile": a.applicant_mobile}, {"name": p.owner.name.strip(), "mobile": p.owner.mobile, "login": (p.owner.login or "").strip().lower() or None}
        fee.append({"code": "TRANSFER", "en": "Fee for a new owner on the permit", "amount": rule["transferFlat"], "basis": "Flat"})
    out["total"] = sum(f["amount"] for f in fee)
    return out


async def _open(db: AsyncSession, ctx: Ctx, no: str, p: ChangeIn, lock: bool) -> Tuple[BpmApplication, Dict[str, Any], More]:
    a, s = await get_app(db, ctx, no, lock=lock), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if p.kind not in describe(a, s, ctx, x)["can"]["change"]:
        if any(c.state in ("FEE_DUE", "OFFICE") for c in x.changes):
            raise conflict("Another change to this permit is still being decided.")
        if p.kind == "EXTEND" and a.status in ("APPROVED", "CONSTRUCTION"):
            ext = s["changes"]["extend"]
            raise conflict(f"More time can be asked for from {ext['openDaysBefore']} days before the permit runs out until {ext['lateDays']} days after, {ext['times']} times at most.")
        raise conflict("The building is already reported finished." if x.notice is not None else "Only a permit that is in force can be changed.")
    return a, s, x


@router.post("/applications/{no}/changes/preview")
async def preview_change(no: str, p: ChangeIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """The checks and the fee a change would get, before it is asked for."""
    a, s, x = await _open(db, ctx, no, p, False)
    got = await _work_out(db, ctx, a, s, x, p)
    return {k: got[k] for k in ("wants", "before", "checks", "nocs", "fee", "total")} | {"ok": all(c["ok"] for c in got["checks"]), "days": s["changes"]["days"], "papers": s["changes"]["transferPapers"] if p.kind == "TRANSFER" else []}


@router.post("/applications/{no}/changes", status_code=201)
async def ask_change(no: str, p: ChangeIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s, x = await _open(db, ctx, no, p, True)
    got = await _work_out(db, ctx, a, s, x, p)
    failed = [c["en"] for c in got["checks"] if not c["ok"]]
    if failed:
        raise bad_request("The new plan breaks these building rules: " + "; ".join(failed) + ".")
    files = {q.code: q.file for q in p.papers}
    if p.kind == "TRANSFER":
        for need in s["changes"]["transferPapers"]:
            if not files.get(need["code"]):
                raise bad_request(f"Attach this paper: {need['en']}.")
    await need_files(db, ctx.tenant_id, no, files.values())
    names = {q["code"]: q["en"] for q in s["changes"]["transferPapers"]}
    now = utcnow()
    c = BpmChange(tenant_id=ctx.tenant_id, change_no=f"{ctx.tenant_id}-BPC-{await next_number(db, ctx.tenant_id, 'change'):07d}", app_no=no, kind=p.kind, state="FEE_DUE", wants_json=json.dumps({**got["wants"], "reason": p.reason.strip()}),
                  before_json=json.dumps(got["before"]), checks_json=json.dumps(got["checks"]), nocs_json=json.dumps(got["nocs"]), papers_json=json.dumps([{"code": k, "en": names.get(k, "Drawing"), "file": v} for k, v in files.items()]),
                  fee_json=json.dumps(got["fee"]), fee=money(got["total"]), asked_by=ctx.name, asked_at=now)
    db.add(c)
    attach(got["drawing"], no, got["checks"])
    await db.flush()
    add_event(a, ctx.name, "CHANGE_ASKED", f"{WORDS[p.kind]} asked for, {c.change_no}: {p.reason.strip()}" + (f". Fee {inr(c.fee)}" if c.fee > 0 else ""))
    if c.fee <= 0:
        await _to_office(db, a, s, c)
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def _to_office(db: AsyncSession, a: BpmApplication, s: Dict[str, Any], c: BpmChange) -> None:
    from .nocs import ask_revised
    c.state, c.due_at = "OFFICE", utcnow() + datetime.timedelta(days=int(s["changes"]["days"]))
    nocs = loads(c.nocs_json, [])
    if nocs:
        c.nocs_json = json.dumps(await ask_revised(db, a, s, nocs, loads(c.wants_json, {})))


async def change_paid(db: AsyncSession, ctx: Any, a: BpmApplication, c: BpmChange, receipt: Any) -> None:
    c.paid_at, c.receipt_no = utcnow(), receipt.receipt_no
    await _to_office(db, a, await settings_of(db, a.tenant_id), c)
    add_event(a, ctx.name, "CHANGE_PAID", f"{WORDS[c.kind]}: {inr(c.fee)} paid, receipt {receipt.receipt_no}. To be decided by {c.due_at:%d %b %Y}")


async def _change(db: AsyncSession, ctx: Ctx, no: str, change_no: str, state: str) -> BpmChange:
    c = await db.scalar(select(BpmChange).where(BpmChange.tenant_id == ctx.tenant_id, BpmChange.app_no == no, BpmChange.change_no == change_no))
    if c is None:
        raise not_found("No such change was asked for.")
    if c.state != state:
        raise conflict("This change is already decided." if c.state not in ("FEE_DUE", "OFFICE") else "Its fee has to be paid first." if c.state == "FEE_DUE" else "It is paid for and with the office now.")
    return c


@router.post("/applications/{no}/changes/{change_no}/withdraw")
async def withdraw(no: str, change_no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    c = await _change(db, ctx, no, change_no, "FEE_DUE")
    c.state, c.decided_at, c.decided_by = "WITHDRAWN", utcnow(), ctx.name
    add_event(a, ctx.name, "CHANGE_WITHDRAWN", f"{WORDS[c.kind]} {c.change_no} taken back")
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/changes/{change_no}/decide")
async def decide_change(no: str, change_no: str, p: DecideIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    c = await _change(db, ctx, no, change_no, "OFFICE")
    remark = (p.remark or "").strip() or None
    if not p.ok and remark is None:
        raise bad_request("Write why it is refused.")
    if p.ok and a.status not in ("APPROVED", "CONSTRUCTION"):
        raise conflict("This permit is no longer in force, so it cannot be changed.")
    wants, now = loads(c.wants_json, {}), utcnow()
    asked = {r.id: r for r in x.requests}
    if p.ok and c.kind == "REVISE":
        if x.notice is not None:
            raise conflict("The building is already reported finished, so its plan cannot be changed.")
        waiting = [n["en"] for n in loads(c.nocs_json, []) if asked[n["id"]].state not in ("RECEIVED", "DEEMED")]
        if waiting:
            raise conflict("These NOCs have to cover the new plan first: " + ", ".join(waiting) + ".")
        # the rules as they are today, not as they were when it was asked for
        b = with_detail(a, x, **{k: wants[v] for k, v in PLAN.items()})
        plan = await plan_at(db, a.tenant_id, a.lat, a.lng, use=a.building_use, height_m=b.height_m)
        site, rows, _ = on_plan(s, b, plan)
        checks = plan_check(s, site) + rows
        checks += [r for r in loads(c.checks_json, []) if r["code"].startswith("DRAWN-")]  # measured on its drawing, which has not changed
        failed = [r["en"] for r in checks if not r["ok"]]
        if failed:
            raise conflict("The new plan breaks these building rules now: " + "; ".join(failed) + ".")
        for k, v in PLAN.items():
            setattr(a, k, wants[v])
        a.scrutiny_json = json.dumps(checks)
        new, had = {n["code"]: asked[n["id"]] for n in loads(c.nocs_json, [])}, {n["code"]: n for n in loads(a.nocs_json, [])}
        nocs = []
        for n in nocs_for(s, site, plan):
            r = new.get(n["code"])
            nocs.append({**n, "ref": r.ref, "at": iso(r.answered_at)} if r is not None else had.get(n["code"], n))
        a.nocs_json = json.dumps(nocs + [n for code, n in had.items() if n.get("ref") and all(code != k["code"] for k in nocs)])
        if plan is not None:
            await remember(db, a.tenant_id, "BPM", a.app_no, plan)
        said = f"{wants['builtUpSqm']:g} sq m on {wants['floors']} floor{'' if wants['floors'] == 1 else 's'}, {wants['heightM']:g} m tall"
    elif p.ok and c.kind == "EXTEND":
        a.valid_until = datetime.datetime.fromisoformat(wants["validUntil"].rstrip("Z"))
        said = f"valid until {a.valid_until:%d %b %Y}"
    elif p.ok:
        a.applicant_name, a.applicant_mobile = wants["name"], wants["mobile"]
        user = await db.scalar(select(User).where(User.tenant_id == a.tenant_id, User.username == wants["login"])) if wants.get("login") else None
        a.applicant_username = user.username if user is not None else None
        said = f"{a.applicant_name} is the owner now" + ("" if user is not None or not wants.get("login") else ". No account was found for the sign-in that was given, so the office keeps the application")
        if x.detail is not None:  # the new owner promises for themself
            x.detail.signed_at = x.detail.signed_by = x.detail.signed_how = x.detail.signed_seal = None
            await look_again(db, a, x.detail)
    else:
        said = remark
        for n in loads(c.nocs_json, []):
            if n.get("id") and asked[n["id"]].state == "ASKED":
                asked[n["id"]].state = "CLOSED"
    c.state, c.decided_by, c.decided_at, c.remark = "DONE" if p.ok else "REFUSED", ctx.name, now, remark
    add_event(a, ctx.name, "CHANGED" if p.ok else "CHANGE_REFUSED", f"{WORDS[c.kind]} {'approved' if p.ok else 'refused'}, {c.change_no}: {said}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.get("/changes")
async def changes(search: Optional[str] = Query(None), state: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx),
                  db: AsyncSession = Depends(get_read_db)):
    """Changes asked for on permits, the one to be decided first on top."""
    need_staff(ctx)
    C, A = BpmChange, BpmApplication
    base = select(C, A).join(A, A.app_no == C.app_no).where(C.tenant_id == ctx.tenant_id, A.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(C.change_no.ilike(like), C.app_no.ilike(like), A.project_name.ilike(like), A.permit_no.ilike(like), A.applicant_name.ilike(like)))
    if kind:
        base = base.where(C.kind == kind)
    views = {"OFFICE": C.state == "OFFICE", "FEE_DUE": C.state == "FEE_DUE", "DONE": C.state == "DONE", "REFUSED": C.state.in_(("REFUSED", "WITHDRAWN"))}
    counts = {k: (await paginate(db, base.where(v), 0, 1))[1] for k, v in views.items()}
    counts["LATE"] = (await paginate(db, base.where(C.state == "OFFICE", C.due_at < utcnow()), 0, 1))[1]
    rows, total = await paginate(db, base.where(views[state]).order_by(C.due_at if state == "OFFICE" else C.asked_at.desc()) if state in views else base.order_by(C.asked_at.desc()), skip, limit)
    more = await more_of(db, ctx.tenant_id, [a.app_no for _, a in rows])
    return {**page([{**change_view(c, more[a.app_no]), "kindEn": WORDS[c.kind], "appNo": a.app_no, "projectName": a.project_name, "permitNo": a.permit_no, "applicantName": a.applicant_name} for c, a in rows], total, skip, limit), "counts": counts}

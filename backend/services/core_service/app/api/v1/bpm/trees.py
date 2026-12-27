"""
Trees, building waste and green features (SRS BPM-FR-022, 024, 017). Trees on the plot are listed; felling or moving one needs leave, new trees in its place
and a deposit that comes back when they have grown. A big building says what waste it makes and where that goes. A green feature that was promised for a
lower fee and never built is paid for.
"""
import datetime
import json
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, counted, page, paginate, utcnow
from app.core.ptx_calc import money
from app.core.tpl_calc import inr
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmTreeCase
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import need_files
from .money import book
from .more import loads, more_of
from .people import after_permit
from .rules import Ctx, add_event, bpm_ctx, describe, fees_for, get_app, need_staff, need_visitor, next_number, settings_of, tell_all
from .site import tree_case, tree_view, waste_tonnes, with_detail
from .visits import SpotIn, record_visit

router = APIRouter()


# ------------------------------------------------------------------------------------------------
# Trees
# ------------------------------------------------------------------------------------------------

class TreeIn(CamelModel):
    species: str = Field(min_length=2, max_length=80)
    girth_cm: float = Field(gt=0, le=2000)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    what: Literal["KEEP", "FELL", "SHIFT"]


class TreesIn(CamelModel):
    trees: List[TreeIn] = Field(min_length=1, max_length=500)
    reason: Optional[str] = Field(None, max_length=1000)
    photos: List[str] = Field(default_factory=list, max_length=10)


class TreeDecideIn(CamelModel):
    ok: bool
    keep: List[int] = Field(default_factory=list, max_length=500)  # places in the list of trees that have to stay after all
    remark: Optional[str] = Field(None, max_length=1000)


class PlantedIn(CamelModel):
    count: int = Field(ge=1, le=5000)
    species: str = Field(min_length=2, max_length=200)
    where: str = Field(min_length=3, max_length=200)
    photos: List[str] = Field(min_length=1, max_length=10)


class GrownIn(CamelModel):
    alive: int = Field(ge=0, le=5000)
    not_felled: bool = False  # the leave was never used
    remark: Optional[str] = Field(None, max_length=1000)
    spot: Optional[SpotIn] = None
    photos: List[str] = Field(default_factory=list, max_length=10)


def _price(s: Dict[str, Any], t: BpmTreeCase, trees: List[Dict[str, Any]]) -> None:
    rule, fell, move = s["trees"], sum(y["what"] == "FELL" for y in trees), sum(y["what"] == "SHIFT" for y in trees)
    t.trees_json = json.dumps(trees)
    t.to_plant = fell * int(rule["plantPerFelled"]) + move * int(rule["plantPerMoved"])
    t.deposit = money(Decimal(str(rule["depositPerFelled"])) * fell + Decimal(str(rule["depositPerMoved"])) * move)


@router.post("/applications/{no}/trees", status_code=201)
async def list_trees(no: str, p: TreesIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if not describe(a, s, ctx, x)["can"]["trees"]:
        raise conflict("The trees are already being dealt with." if tree_case(x) is not None else "Trees are listed after the fee is paid and before the building is finished.")
    trees = [t.model_dump(by_alias=True) for t in p.trees]
    touch = [t for t in trees if t["what"] != "KEEP"]
    if touch and not (p.reason or "").strip():
        raise bad_request("Write why these trees cannot stay.")
    if touch and not p.photos:
        raise bad_request("Attach a photo of the trees that cannot stay.")
    t = BpmTreeCase(tenant_id=ctx.tenant_id, case_no=f"{ctx.tenant_id}-TRE-{await next_number(db, ctx.tenant_id, 'trees'):07d}", app_no=no, reason=(p.reason or "").strip() or None, photos_json=json.dumps(await need_files(db, ctx.tenant_id, no, p.photos)),
                    state="ASKED" if touch else "LISTED", asked_by=ctx.name, asked_at=utcnow())
    _price(s, t, trees)
    db.add(t)
    add_event(a, ctx.name, "TREES_LISTED", f"{counted(len(trees), 'tree')} listed" + (f"; leave asked for {len(touch)}, {t.case_no}" if touch else ", all of them stay"))
    await db.commit()
    return await tell_all(db, a, s, ctx)


def _give_leave(s: Dict[str, Any], t: BpmTreeCase, n: int) -> None:
    now = utcnow()
    t.state, t.leave_no = "GIVEN", f"{t.tenant_id}/TREE/{now:%Y}/{n:05d}"
    t.leave_until = now.date() + datetime.timedelta(days=int(s["trees"]["leaveDays"]))


@router.post("/applications/{no}/trees/decide")
async def decide_trees(no: str, p: TreeDecideIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    t = tree_case((await more_of(db, ctx.tenant_id, [no]))[no])
    if t is None or t.state != "ASKED":
        raise conflict("No trees are waiting for an answer.")
    remark, trees = (p.remark or "").strip() or None, loads(t.trees_json, [])
    if any(i < 0 or i >= len(trees) for i in p.keep):
        raise bad_request("One of the trees is not on the list.")
    if not p.ok and remark is None:
        raise bad_request("Write why the trees have to stay.")
    t.decided_by, t.decided_at, t.remark = ctx.name, utcnow(), remark
    for i in p.keep:
        trees[i]["what"] = "KEEP"
    if p.ok and all(y["what"] == "KEEP" for y in trees):
        raise bad_request("Every tree stays, so refuse the leave instead.")
    if not p.ok:
        t.state = "REFUSED"
        add_event(a, ctx.name, "TREES_REFUSED", f"Every tree has to stay, {t.case_no}: {remark}")
    else:
        _price(s, t, trees)
        said = f"{sum(y['what'] == 'FELL' for y in trees)} may be felled and {sum(y['what'] == 'SHIFT' for y in trees)} moved; {counted(t.to_plant, 'new tree')} to plant"
        if t.deposit > 0:
            t.state = "DEPOSIT"
            add_event(a, ctx.name, "TREES_DECIDED", f"{said}. The leave is given when the deposit of {inr(t.deposit)} is paid")
        else:
            _give_leave(s, t, await next_number(db, ctx.tenant_id, "tree-leave"))
            add_event(a, ctx.name, "TREES_DECIDED", f"{said}. Leave {t.leave_no}, until {t.leave_until:%d %b %Y}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def deposit_paid(db: AsyncSession, ctx: Any, a: BpmApplication, t: BpmTreeCase, receipt: Any) -> None:
    s = await settings_of(db, a.tenant_id)
    t.paid_at = utcnow()
    _give_leave(s, t, await next_number(db, a.tenant_id, "tree-leave"))
    add_event(a, ctx.name, "TREES_PAID", f"Deposit of {inr(t.deposit)} for the trees paid, receipt {receipt.receipt_no}. Leave {t.leave_no}, until {t.leave_until:%d %b %Y}")


@router.post("/applications/{no}/trees/planted")
async def planted(no: str, p: PlantedIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    t = tree_case((await more_of(db, ctx.tenant_id, [no]))[no])
    if t is None or t.state != "GIVEN":
        raise conflict("No new trees are waited for on this application.")
    if p.count < t.to_plant:
        raise bad_request(f"{counted(t.to_plant, 'new tree')} {'has' if t.to_plant == 1 else 'have'} to be planted, not {p.count}.")
    t.planted_json, t.planted_at, t.state = json.dumps([{"count": p.count, "species": p.species.strip(), "where": p.where.strip(), "photos": await need_files(db, ctx.tenant_id, no, p.photos)}]), utcnow(), "PLANTED"
    add_event(a, ctx.name, "TREES_PLANTED", f"{counted(p.count, 'new tree')} planted: {p.species.strip()}, {p.where.strip()}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.post("/applications/{no}/trees/check")
async def check_trees(no: str, p: GrownIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """How many of the new trees live. The deposit goes back for those, after the approval every refund needs."""
    need_visitor(ctx)
    a, s = await get_app(db, ctx, no, lock=True, visit=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    t = tree_case(x)
    if t is None or t.state not in ("PLANTED", "GIVEN") or (t.state == "GIVEN" and not p.not_felled):
        raise conflict("The new trees have to be planted first." if t is not None and t.state == "GIVEN" else "No trees are waiting to be checked.")
    if any(f.state == "ASKED" for f in x.refunds):
        raise conflict("Another refund on this application is waiting to be decided. Decide that one first.")
    share = Decimal(1) if p.not_felled else min(Decimal(p.alive) / Decimal(t.to_plant), Decimal(1)) if t.to_plant else Decimal(1)
    await record_visit(db, ctx, a, s, x, "TREES", p.spot, p.photos, facts={"alive": p.alive}, ref=t.case_no)
    back = money(t.deposit * share)
    held = (await book.paid_parts(db, ctx.tenant_id, a.app_no)).get("TREE_DEPOSIT", Decimal("0"))
    t.alive, t.state, t.closed_at, t.remark = p.alive, "CLOSED", utcnow(), (p.remark or "").strip() or t.remark
    said = "The leave was not used" if p.not_felled else f"{p.alive} of {counted(t.to_plant, 'new tree')} {'lives' if p.alive == 1 else 'live'}"
    if back > 0 and held > 0:
        r = await book.ask_refund(db, ctx, a, {"TREE_DEPOSIT": Decimal(100) * min(back, held) / held}, f"Deposit for trees, {t.case_no}: {said[0].lower() + said[1:]}")
        said += f". {inr(r.amount)} of the deposit to be given back, {r.refund_no}" if r is not None else ""
    add_event(a, ctx.name, "TREES_CHECKED", said)
    await db.commit()
    return await tell_all(db, a, s, ctx)


@router.get("/trees")
async def tree_cases(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    need_staff(ctx)
    T, A = BpmTreeCase, BpmApplication
    base = select(T, A).join(A, A.app_no == T.app_no).where(T.tenant_id == ctx.tenant_id, A.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(T.case_no.ilike(like), T.app_no.ilike(like), T.leave_no.ilike(like), T.trees_json.ilike(like), A.project_name.ilike(like), A.applicant_name.ilike(like)))
    views = {"ASKED": ("ASKED",), "DEPOSIT": ("DEPOSIT",), "GIVEN": ("GIVEN",), "PLANTED": ("PLANTED",), "CLOSED": ("CLOSED", "REFUSED", "LISTED")}
    counts = {k: (await paginate(db, base.where(T.state.in_(v)), 0, 1))[1] for k, v in views.items()}
    rows, total = await paginate(db, (base.where(T.state.in_(views[state])) if state in views else base).order_by(T.asked_at.desc()), skip, limit)
    return {**page([{**tree_view(t), "appNo": a.app_no, "projectName": a.project_name, "address": a.address, "applicantName": a.applicant_name} for t, a in rows], total, skip, limit), "counts": counts}


# ------------------------------------------------------------------------------------------------
# Building waste
# ------------------------------------------------------------------------------------------------

class WasteIn(CamelModel):
    demolish_sqm: float = Field(0, ge=0, le=1_000_000)       # what stands there and comes down first
    tonnes: Optional[float] = Field(None, gt=0, le=1_000_000)  # empty: the city's estimate
    reuse_pct: float = Field(0, ge=0, le=100)
    goes_to: str = Field(min_length=3, max_length=200)
    carrier: str = Field(min_length=2, max_length=150)
    kept: str = Field(min_length=3, max_length=200)          # how it is stored on the plot until then


@router.post("/applications/{no}/waste")
async def send_waste(no: str, p: WasteIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if not describe(a, s, ctx, x)["can"]["waste"]:
        raise conflict("No building waste plan is waited for on this application.")
    guess = waste_tonnes(s, a.built_up_sqm, p.demolish_sqm)
    x.detail.waste_json = json.dumps({"demolishSqm": p.demolish_sqm, "tonnes": p.tonnes or guess, "estimateT": guess, "reusePct": p.reuse_pct, "goesTo": p.goes_to.strip(), "carrier": p.carrier.strip(), "kept": p.kept.strip(), "at": utcnow().isoformat() + "Z", "sent": False})
    add_event(a, ctx.name, "WASTE_PLAN", f"Building waste plan: about {p.tonnes or guess:g} tonnes, {p.reuse_pct:g}% used again, the rest to {p.goes_to.strip()} with {p.carrier.strip()}")
    await db.flush()
    if a.permit_no:
        await after_permit(db, a, s)
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# A green feature that was promised and not built
# ------------------------------------------------------------------------------------------------

class DropIn(CamelModel):
    features: List[str] = Field(min_length=1, max_length=10)
    remark: str = Field(min_length=5, max_length=500)


@router.post("/applications/{no}/green/drop")
async def drop_green(no: str, p: DropIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """The building stands without it: the feature is taken off the promise and the rebate it earned is owed."""
    need_staff(ctx)
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if not describe(a, s, ctx, x)["can"]["dropGreen"]:
        raise conflict("A green feature is given up only after the final inspection did not find it, and only once.")
    green = loads(x.detail.green_json, {})
    gone = [c for c in green["features"] if c in p.features]
    if len(gone) != len(set(p.features)):
        raise bad_request("One of these features was not promised.")

    def permit_fee(features: List[str]) -> int:
        b = SimpleNamespace(**{**vars(with_detail(a, x)), "green": {**green, "features": features}})
        return next((f["amount"] for f in fees_for(s, a.route, b)[1] if f["code"] == "PERMIT"), 0)

    back = permit_fee([c for c in green["features"] if c not in gone]) - permit_fee(green["features"])
    x.detail.green_json = json.dumps({**green, "dropped": gone, **({"back": back} if back > 0 else {})})
    names = {f["code"]: f["en"] for f in s["green"]["features"]}
    add_event(a, ctx.name, "GREEN_DROPPED", f"Not built: {', '.join(names[c] for c in gone)}. {p.remark.strip()}" + (f". The rebate of {inr(Decimal(back))} has to be paid back" if back > 0 else ""))
    await db.commit()
    return await tell_all(db, a, s, ctx)

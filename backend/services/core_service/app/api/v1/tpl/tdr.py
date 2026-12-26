"""
Transferable development rights (SRS TPL-FR-015, 016): a certificate for land given up, the ledger of its issue, transfer and use, and use in stages on a
building permission: a part when it is permitted, the rest before the building may be occupied.

Every change of what is left on a certificate is one statement that refuses to take more than is there, with a row of the ledger beside it.
"""
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.tpl_calc import HALF_PAISA, ZERO, document_code, inr, money
from app.db.bpm_models import BpmApplication
from app.db.session import get_read_db, get_write_db
from app.db.tpl_land_models import TplHandoff, TplTaking, TplTdr, TplTdrEntry
from app.db.tpl_models import TplCase
from app.db.tpl_money_models import TplLedger
from app.schemas.tpl import DecideIn, ReasonIn, TdrIn, TdrTransferIn, TdrUseIn

from .cases import FLOWS, OWNER, Act, due_of, ref_of, row
from .common import TplContext, audit, day_text, get_setting, history, new_doc_no, note, post, take_off, tell, tpl_context, ward_number, wards_of
from .forms import ask, option
from .handoff import DELIVER, after_save, hand_over

router = APIRouter()
T, E = TplTdr, TplTdrEntry
SQM = Decimal("0.01")
WHY = {"ROAD": ("Land given for a road", "రోడ్డుకు ఇచ్చిన భూమి"), "HERITAGE": ("Heritage building kept", "వారసత్వ భవన పరిరక్షణ"), "WATER": ("Land given beside a lake or river", "చెరువు లేదా నది పక్కన ఇచ్చిన భూమి"), "AMENITY": ("Land given for a park or amenity", "పార్కు లేదా సౌకర్యానికి ఇచ్చిన భూమి"),
       "TRANSFER": ("Bought from another holder", "మరొకరి నుండి కొన్నది")}
STATES = {"PROPOSED": ("Waiting for the Commissioner", "కమిషనర్ ఆమోదం కోసం"), "ACTIVE": ("Can be used", "వినియోగించవచ్చు"), "USED": ("Used up", "పూర్తిగా వినియోగించారు"), "STOPPED": ("Stopped", "నిలిపివేశారు"), "REFUSED": ("Refused", "తిరస్కరించారు")}
KIND = {"ISSUE": ("Issued", "జారీ"), "OUT": ("Transferred", "బదిలీ"), "USE": ("Used", "వినియోగం"), "BACK": ("Given back", "తిరిగి చేర్చారు")}
PAYS = ("DEVELOPMENT", "IMPACT", "BETTERMENT", "OPEN_SPACE")  # what rights may pay a part of


def area(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(SQM)


def told(value: Any) -> str:
    v = f"{area(value):,.2f}"
    return f"{v.rstrip('0').rstrip('.')} sq m"


def tdr_dict(t: TplTdr, wards: Dict[str, Any], citizen: bool = False) -> Dict[str, Any]:
    from .common import mask_mobile
    return {"tdrNo": t.tdr_no, "holder": t.holder, "mobile": mask_mobile(t.mobile) if citizen else t.mobile, "why": t.why, "whyText": WHY[t.why][0], "whyTextTe": WHY[t.why][1], "fromNo": t.from_no, "wardNumber": ward_number(wards, t.ward_id), "landSqm": t.land_sqm,
            "rightsSqm": t.rights_sqm, "leftSqm": t.left_sqm, "landValue": t.land_value, "worth": worth_of(t, t.left_sqm) if t.land_value else None, "state": t.state, "stateText": STATES[t.state][0], "stateTextTe": STATES[t.state][1], "code": t.code, "issuedOn": t.issued_on,
            "proposedBy": None if citizen else t.proposed_by, "issuedBy": t.issued_by, "note": t.note, "createdAt": t.created_at}


def worth_of(t: TplTdr, sqm_: Any) -> Decimal:
    """What a part of the rights pays: the value of the land it stands for."""
    return money(Decimal(str(sqm_)) * Decimal(str(t.land_sqm)) / Decimal(str(t.rights_sqm)) * Decimal(str(t.land_value or 0)))


async def the_tdr(db: AsyncSession, ctx: TplContext, no: str, lock: bool = False) -> TplTdr:
    stmt = select(T).where(T.tenant_id == ctx.tenant_id, T.tdr_no == (no or "").strip().upper())
    t = await db.scalar(stmt.with_for_update() if lock else stmt)
    if t is None or (ctx.is_citizen and t.username != ctx.username):
        raise not_found("This certificate was not found.")
    return t


async def take(db: AsyncSession, ctx: TplContext, t: TplTdr, sqm_: Any, kind: str, other: Optional[str], text: str, *, module: Optional[str] = None, stage: Optional[str] = None) -> None:
    """Takes a part off a certificate. Of two people using it at the same moment the second is refused."""
    sqm_ = area(sqm_)
    done = await db.execute(update(T).where(T.id == t.id, T.state == "ACTIVE", T.left_sqm >= sqm_).values(left_sqm=T.left_sqm - sqm_).execution_options(synchronize_session=False))
    if done.rowcount != 1:
        await db.refresh(t)
        raise conflict(f"{t.tdr_no} is not in use." if t.state != "ACTIVE" else f"Only {told(t.left_sqm)} is left on {t.tdr_no}.")
    db.add(E(tenant_id=ctx.tenant_id, tdr_no=t.tdr_no, kind=kind, sqm=-sqm_, other_no=other, module=module, stage=stage, text=text, created_by=ctx.username))
    await db.flush()
    await db.refresh(t)
    if area(t.left_sqm) <= 0:
        t.state = "USED"
    note(db, ctx, "TDR", t.tdr_no, text)


async def put_back(db: AsyncSession, ctx: TplContext, t: TplTdr, sqm_: Any, other: Optional[str], text: str) -> None:
    sqm_ = area(sqm_)
    await db.execute(update(T).where(T.id == t.id).values(left_sqm=T.left_sqm + sqm_).execution_options(synchronize_session=False))
    db.add(E(tenant_id=ctx.tenant_id, tdr_no=t.tdr_no, kind="BACK", sqm=sqm_, other_no=other, text=text, created_by=ctx.username))
    await db.flush()
    await db.refresh(t)
    if t.state == "USED":
        t.state = "ACTIVE"
    note(db, ctx, "TDR", t.tdr_no, text)


async def propose(db: AsyncSession, ctx: TplContext, *, holder: str, mobile: Optional[str], username: Optional[str], why: str, land: Any, value: Any, ward_id: Optional[str] = None, from_no: Optional[str] = None, rights: Any = None, text: Optional[str] = None) -> TplTdr:
    """A certificate for the Commissioner to issue. The rights it earns follow the city's table."""
    if rights is None:
        rights = area(land) * Decimal(str((await get_setting(db, ctx.tenant_id, "tdr"))["times"][why]))
    t = TplTdr(tenant_id=ctx.tenant_id, tdr_no=await new_doc_no(db, ctx.tenant_id, "TDR", "tdr"), holder=holder, mobile=mobile, username=username, why=why, from_no=from_no, ward_id=ward_id, land_sqm=area(land), rights_sqm=area(rights), left_sqm=area(rights),
               land_value=money(value) if value else None, proposed_by=ctx.username, note=text)
    db.add(t)
    await db.flush()
    note(db, ctx, "TDR", t.tdr_no, f"Proposed: {told(t.rights_sqm)} of rights for {told(t.land_sqm)} of land")
    return t


@router.get("/tdrs")
async def list_tdrs(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("tdr.view", "portal.use")
    base = select(T).where(T.tenant_id == ctx.tenant_id)
    if ctx.is_citizen:
        base = base.where(T.username == ctx.username)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(T.tdr_no.ilike(like), T.holder.ilike(like), T.mobile.ilike(like), T.from_no.ilike(like)))
    counts = {"all": 0, **{s: 0 for s in STATES}}
    for s, n in (await db.execute(base.with_only_columns(T.state, func.count()).group_by(T.state))).all():
        counts[s] += n
        counts["all"] += n
    issued = (await db.execute(base.where(T.state.in_(("ACTIVE", "USED", "STOPPED")), T.why != "TRANSFER").with_only_columns(func.coalesce(func.sum(T.rights_sqm), 0)))).scalar()
    left = (await db.execute(base.where(T.state == "ACTIVE").with_only_columns(func.coalesce(func.sum(T.left_sqm), 0)))).scalar()
    rows, total = await paginate(db, (base.where(T.state == state.upper()) if state else base).order_by(T.state != "PROPOSED", T.created_at.desc(), T.tdr_no.desc()), skip, limit)
    wards = await wards_of(db, ctx.tenant_id)
    return {**page([tdr_dict(t, wards, ctx.is_citizen) for t, in rows], total, skip, limit), "counts": counts, "sums": {"issued": area(issued), "left": area(left)}}


@router.get("/tdrs/setup")
async def tdr_setup(ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("tdr.view", "portal.use")
    s = await get_setting(db, ctx.tenant_id, "tdr")
    return {"kinds": [{"code": k, "name": WHY[k][0], "nameTe": WHY[k][1], "times": x} for k, x in s["times"].items()], "permissionPercent": s["permissionPercent"], "isSample": bool(s.get("isSample"))}


@router.post("/tdrs", status_code=201)
async def new_tdr(p: TdrIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """For land given beside a lake, for an amenity or for a heritage building kept. Land given for a road is proposed from the road's own page."""
    ctx.require("tdr.manage")
    from .check import find_spot
    ward = (await find_spot(db, ctx.tenant_id, number=p.number)).ward_id if (p.number or "").strip() else None
    t = await propose(db, ctx, holder=p.holder, mobile=p.mobile, username=await _user_of(db, ctx.tenant_id, p.number), why=p.why, land=p.land_sqm, value=p.land_value, ward_id=ward, from_no=p.deed_no, text=p.note)
    audit(db, ctx, "TDR_PROPOSED", "tdr", t.tdr_no, None, {"why": t.why, "landSqm": t.land_sqm, "rightsSqm": t.rights_sqm})
    await db.commit()
    return {"tdrNo": t.tdr_no, "message": f"{t.tdr_no} proposed: {told(t.rights_sqm)} of rights. The Commissioner issues it."}


async def _user_of(db: AsyncSession, tenant_id: str, number: Optional[str]) -> Optional[str]:
    from .check import find_spot
    from .enforce import owner_of
    if not (number or "").strip():
        return None
    return (await owner_of(db, tenant_id, (await find_spot(db, tenant_id, number=number)).property_id))[2]


@router.get("/tdrs/{tdr_no}")
async def one_tdr(tdr_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("tdr.view", "portal.use")
    t = await the_tdr(db, ctx, tdr_no)
    left, lines = Decimal("0"), []
    for e in (await db.execute(select(E).where(E.tenant_id == ctx.tenant_id, E.tdr_no == t.tdr_no).order_by(E.created_at, E.kind != "ISSUE", E.id))).scalars().all():
        left += area(e.sqm)
        lines.append({"kind": e.kind, "kindText": KIND[e.kind][0], "kindTextTe": KIND[e.kind][1], "sqm": e.sqm, "left": left, "otherNo": e.other_no, "stage": e.stage, "text": e.text, "by": None if ctx.is_citizen else e.created_by, "at": e.created_at})
    waiting = [{"appNo": d["appNo"], "rest": d["rest"], "total": d["total"]} for h in await _uses(db, ctx.tenant_id) if (d := loads(h.details_json, {})).get("tdrNo") == t.tdr_no and Decimal(str(d.get("rest") or 0)) > 0]
    mine = (ctx.is_citizen and t.username == ctx.username) or ctx.can("tdr.manage")
    return {**tdr_dict(t, await wards_of(db, ctx.tenant_id), ctx.is_citizen), "ledger": lines[::-1], "waiting": waiting, "history": await history(db, ctx.tenant_id, "TDR", t.tdr_no, public=ctx.is_citizen),
            "can": {"decide": ctx.can("tdr.approve") and t.state == "PROPOSED", "transfer": mine and t.state == "ACTIVE", "use": mine and t.state == "ACTIVE", "stop": ctx.can("tdr.approve") and t.state == "ACTIVE", "resume": ctx.can("tdr.approve") and t.state == "STOPPED", "print": t.code is not None}}


@router.post("/tdrs/{tdr_no}/decide")
async def decide_tdr(tdr_no: str, p: DecideIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("tdr.approve")
    t = await the_tdr(db, ctx, tdr_no, lock=True)
    if t.state != "PROPOSED":
        raise bad_request("This is already decided.")
    if t.proposed_by == ctx.username:
        raise bad_request("Somebody else has to decide what you proposed.")
    if p.approve:
        t.state, t.issued_by, t.issued_on = "ACTIVE", ctx.username, today()
        t.code = document_code("TDR", t.tdr_no, t.rights_sqm)
        db.add(E(tenant_id=ctx.tenant_id, tdr_no=t.tdr_no, kind="ISSUE", sqm=t.rights_sqm, other_no=t.from_no, text=f"Issued: {WHY[t.why][0].lower()}", created_by=ctx.username))
        note(db, ctx, "TDR", t.tdr_no, f"Issued for {told(t.rights_sqm)}")
        await tell(db, ctx.tenant_id, t.mobile, "TDR", f"Development rights certificate {t.tdr_no} is issued to you for {told(t.rights_sqm)}. Code {t.code}.", f"అభివృద్ధి హక్కుల పత్రం {t.tdr_no} జారీ అయింది: {area(t.rights_sqm):,.2f} చ.మీ. కోడ్ {t.code}.", ref=("TDR", t.tdr_no))
    else:
        if not (p.note or "").strip():
            raise bad_request("Say why it is refused.")
        t.state, t.note = "REFUSED", p.note
        note(db, ctx, "TDR", t.tdr_no, f"Refused: {p.note}")
        if t.why == "TRANSFER":
            await put_back(db, ctx, await the_tdr(db, ctx, t.from_no, lock=True), t.rights_sqm, t.tdr_no, f"Transfer {t.tdr_no} was refused")
        await tell(db, ctx.tenant_id, t.mobile, "TDR", f"{t.tdr_no} was refused: {p.note}", f"{t.tdr_no} తిరస్కరించబడింది: {p.note}", ref=("TDR", t.tdr_no))
    audit(db, ctx, "TDR_DECIDED", "tdr", t.tdr_no, None, {"approved": p.approve, "note": p.note})
    k = await db.scalar(select(TplTaking).where(TplTaking.tenant_id == ctx.tenant_id, TplTaking.tdr_no == t.tdr_no).with_for_update())
    if k is not None:
        from .roads import rights_decided
        await rights_decided(db, ctx, k, t)
    await db.commit()
    await after_save(db, ctx)
    return {"message": f"{t.tdr_no} issued." if p.approve else "Refused. The holder has been told."}


@router.post("/tdrs/{tdr_no}/transfer", status_code=201)
async def transfer(tdr_no: str, p: TdrTransferIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """The part sold leaves this certificate now, so it cannot be sold twice, and becomes a new one when the Commissioner agrees."""
    ctx.require("tdr.manage", "portal.use")
    t = await the_tdr(db, ctx, tdr_no)
    if p.mobile == t.mobile:
        raise bad_request("This is the holder's own mobile number.")
    if area(p.sqm) <= 0:
        raise bad_request("Give at least 0.01 sq m.")
    share = Decimal(str(t.land_sqm)) * area(p.sqm) / Decimal(str(t.rights_sqm))
    new = await propose(db, ctx, holder=p.to, mobile=p.mobile, username=None, why="TRANSFER", land=max(share, SQM), value=t.land_value, ward_id=t.ward_id, from_no=t.tdr_no, rights=p.sqm, text=p.deed_no)
    await take(db, ctx, t, p.sqm, "OUT", new.tdr_no, f"{told(p.sqm)} to {p.to} by deed {p.deed_no}")
    audit(db, ctx, "TDR_TRANSFERRED", "tdr", t.tdr_no, None, {"to": p.to, "sqm": p.sqm, "newNo": new.tdr_no})
    await db.commit()
    return {"tdrNo": new.tdr_no, "message": f"{told(p.sqm)} goes to {p.to} as {new.tdr_no} when the Commissioner agrees."}


@router.post("/tdrs/{tdr_no}/{how}")
async def stop_or_resume(tdr_no: str, how: str, p: ReasonIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """Stopped by a court or a doubt about the land, and allowed again."""
    if how not in ("stop", "resume"):
        raise not_found("This step is not known.")
    ctx.require("tdr.approve")
    t = await the_tdr(db, ctx, tdr_no, lock=True)
    if t.state != ("ACTIVE" if how == "stop" else "STOPPED"):
        raise bad_request("This certificate is not in that state.")
    t.state = "STOPPED" if how == "stop" else "ACTIVE"
    note(db, ctx, "TDR", t.tdr_no, f"{'Stopped' if how == 'stop' else 'Allowed again'}: {p.reason}")
    audit(db, ctx, f"TDR_{how.upper()}", "tdr", t.tdr_no, None, {"reason": p.reason})
    await db.commit()
    return {"message": "Stopped. Nobody can use or sell it." if how == "stop" else "It can be used again."}


# ------------------------------------------------------------------------------------------------
# Used on a building
# ------------------------------------------------------------------------------------------------

async def _uses(db: AsyncSession, tenant_id: str, app_no: Optional[str] = None) -> List[TplHandoff]:
    stmt = select(TplHandoff).where(TplHandoff.tenant_id == tenant_id, TplHandoff.module == "BPM", TplHandoff.kind == "RIGHTS")
    return [h for h in (await db.execute(stmt)).scalars().all() if app_no is None or loads(h.details_json, {}).get("appNo") == app_no]


@router.post("/tdr-uses", status_code=201)
async def use_on_building(p: TdrUseIn, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Rights loaded on a building application: the configured part now, the rest before its occupancy certificate. Asked again for the same building and
    certificate, it takes the rest.
    """
    ctx.require("tdr.manage", "portal.use")
    t = await the_tdr(db, ctx, p.tdr_no)
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id, func.upper(BpmApplication.app_no) == p.app_no.strip().upper()).with_for_update())
    if a is None or (ctx.is_citizen and a.applicant_username != ctx.username):
        raise not_found(f"Building application {p.app_no} was not found.")
    if a.status in ("REJECTED", "REVOKED", "OC_ISSUED"):
        raise bad_request("This building application is closed.")
    key = f"{a.app_no} {t.tdr_no}"[:60]
    h = next((x for x in await _uses(db, ctx.tenant_id, a.app_no) if x.ref_no == key), None)
    if h is None:
        if p.sqm is None or area(p.sqm) <= 0:
            raise bad_request("Say how much floor area the rights are for.")
        total = area(p.sqm)
        if total > area(t.left_sqm):
            raise conflict(f"Only {told(t.left_sqm)} is left on {t.tdr_no}.")
        first = area(total * Decimal(str((await get_setting(db, ctx.tenant_id, "tdr"))["permissionPercent"])) / 100)
        await take(db, ctx, t, first, "USE", a.app_no, f"{told(first)} used on {a.app_no}, {a.project_name}", module="BPM", stage="PERMISSION")
        await hand_over(db, ctx, "BPM", "RIGHTS", key, f"{told(total)} of development rights for {a.app_no}", ward_id=t.ward_id, details={"appNo": a.app_no, "tdrNo": t.tdr_no, "total": total, "first": first, "rest": total - first})
        said = f"{told(first)} used now. The other {told(total - first)} is taken before the building may be occupied." if total > first else f"{told(first)} used."
    else:
        d = loads(h.details_json, {})
        rest = area(d.get("rest") or 0)
        if rest <= 0:
            raise bad_request("All of it is already used on this building.")
        await take(db, ctx, t, rest, "USE", a.app_no, f"The other {told(rest)} used on {a.app_no}, before occupancy", module="BPM", stage="OCCUPANCY")
        h.details_json = dumps({**d, "rest": 0})
        from app.api.v1.bpm import add_event
        add_event(a, "Town Planning", "RIGHTS_USED", f"The rest of the development rights, {told(rest)}, taken from {t.tdr_no}")
        said = f"The other {told(rest)} is used. The building may now get its occupancy certificate."
    audit(db, ctx, "TDR_USED", "tdr", t.tdr_no, None, {"appNo": a.app_no, "sqm": p.sqm})
    await db.commit()
    await after_save(db, ctx)
    return {"message": said}


async def _tell_building(db: AsyncSession, ctx: TplContext, h: TplHandoff) -> str:
    from app.api.v1.bpm import add_event
    d = loads(h.details_json, {})
    a = await db.scalar(select(BpmApplication).where(BpmApplication.tenant_id == ctx.tenant_id, BpmApplication.app_no == d["appNo"]).with_for_update())
    add_event(a, "Town Planning", "RIGHTS_USED", f"{told(d['total'])} of extra floor area by development rights {d['tdrNo']}: {told(d['first'])} taken now" + (f", {told(d['rest'])} before occupancy" if Decimal(str(d["rest"])) > 0 else ""))
    return f"noted on {a.app_no}"


DELIVER[("BPM", "RIGHTS")] = _tell_building


async def rights_waiting(db: AsyncSession, tenant_id: str, app_no: str) -> Optional[str]:
    """Why a building may not be occupied yet: a part of the rights it was built on has not been used up. Asked by Building Permissions."""
    for h in await _uses(db, tenant_id, app_no):
        d = loads(h.details_json, {})
        if area(d.get("rest") or 0) > 0:
            return f"{told(d['rest'])} of development rights {d['tdrNo']} must still be taken for this building. Town Planning does it on the certificate's page."
    return None


# ------------------------------------------------------------------------------------------------
# Used to pay a part of the charges (TPL-FR-016)
# ------------------------------------------------------------------------------------------------

async def _usable(db: AsyncSession, case: TplCase) -> List[TplTdr]:
    who = [x for x in (T.username == case.username if case.username else None, T.mobile == case.mobile if case.mobile else None) if x is not None]
    return list((await db.execute(select(T).where(T.tenant_id == case.tenant_id, T.state == "ACTIVE", T.land_value.is_not(None), or_(*who)).order_by(T.issued_on, T.tdr_no))).scalars().all()) if who else []


async def _may_pay(db: AsyncSession, case: TplCase) -> Decimal:
    """How much of what is owed rights may still pay."""
    L = TplLedger
    sums = dict((await db.execute(select(L.component, func.sum(L.amount)).where(L.tenant_id == case.tenant_id, L.ref_type == "CASE", L.ref_no == case.case_no, L.txn_type.not_in(("PAYMENT", "REFUND"))).group_by(L.component))).all())
    percent = Decimal(str((await get_setting(db, case.tenant_id, "charges"))["tdrMayPayPercent"]))
    most = money(sum((money(sums.get(c) or 0) for c in PAYS), ZERO) * percent / 100) + money(sums.get("TDR_USED") or 0)
    return max(min(most, await due_of(db, case)), ZERO)


async def _can_pay(db: AsyncSession, ctx: TplContext, case: TplCase) -> bool:
    return bool(await _usable(db, case)) and await _may_pay(db, case) > HALF_PAISA


async def _pay_asks(db: AsyncSession, ctx: TplContext, case: TplCase) -> List[Dict[str, Any]]:
    most = await _may_pay(db, case)
    return [ask("tdrNo", "Certificate", "select", te="పత్రం", options=[option(t.tdr_no, f"{t.tdr_no}, worth {inr(worth_of(t, t.left_sqm))}") for t in await _usable(db, case)]),
            ask("amount", "Amount to pay with it (₹)", "money", te="చెల్లించే మొత్తం (₹)", min=1, max=float(most), value=float(most), hint=f"Up to {inr(most)} of these charges")]


async def _pay(db: AsyncSession, ctx: TplContext, case: TplCase, v: Dict[str, Any]) -> str:
    t = await db.scalar(select(T).where(T.tenant_id == ctx.tenant_id, T.tdr_no == v["tdrNo"]))
    amount = min(money(v["amount"]), await _may_pay(db, case))
    each = Decimal(str(t.land_sqm)) / Decimal(str(t.rights_sqm)) * Decimal(str(t.land_value))
    need = (amount / each).quantize(SQM, rounding="ROUND_UP")
    if need > area(t.left_sqm):
        raise bad_request(f"{t.tdr_no} is worth {inr(worth_of(t, t.left_sqm))}. Give a smaller amount.")
    await take(db, ctx, t, need, "USE", case.case_no, f"{told(need)} used to pay {inr(amount)} of {case.case_no}", module="TPL")
    await take_off(db, ctx, ref_of(case), amount, "TDR_USED", "ADJUSTMENT", f"Paid with development rights {t.tdr_no}")
    note(db, ctx, "CASE", case.case_no, f"{inr(amount)} paid with development rights {t.tdr_no}", te=f"అభివృద్ధి హక్కులు {t.tdr_no}తో {inr(amount)} చెల్లించారు")
    left = await due_of(db, case)
    if left <= HALF_PAISA:
        from .money import after_paid
        await after_paid(db, ctx, case)
        return f"{inr(amount)} paid with rights. Nothing more is owed."
    return f"{inr(amount)} paid with rights. {inr(left)} is still to be paid."


async def give_back(db: AsyncSession, ctx: TplContext, case: TplCase) -> None:
    """The case ends before its charges were paid: rights already used on them go back to their certificates."""
    rows = (await db.execute(select(E.tdr_no, func.sum(E.sqm)).where(E.tenant_id == ctx.tenant_id, E.other_no == case.case_no, E.kind.in_(("USE", "BACK"))).group_by(E.tdr_no))).all()
    used = [(no, -area(left)) for no, left in rows if area(left) < 0]
    if not used:
        return
    paid = await db.scalar(select(func.sum(TplLedger.amount)).where(TplLedger.tenant_id == ctx.tenant_id, TplLedger.ref_type == "CASE", TplLedger.ref_no == case.case_no, TplLedger.component == "TDR_USED"))
    await post(db, ctx, ref_of(case), "ADJUSTMENT", "TDR_USED", "FEE", -money(paid or 0), narration="Development rights given back: the application ended")
    for no, back in used:
        t = await db.scalar(select(T).where(T.tenant_id == ctx.tenant_id, T.tdr_no == no).with_for_update())
        await put_back(db, ctx, t, back, case.case_no, f"{told(back)} given back: {case.case_no} ended before it was paid")


for _kind in ("LAND_USE", "LAYOUT", "PLOTS", "LRS"):
    FLOWS[_kind].acts.append(Act("USE_RIGHTS", "Pay part with development rights", ("CHARGES",), OWNER, _pay, _pay_asks, show=_can_pay, te="అభివృద్ధి హక్కులతో కొంత చెల్లించండి", intro="Rights you hold can pay a part of the development charges."))


@router.get("/tdrs/{tdr_no}/paper")
async def tdr_paper(tdr_no: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("tdr.view", "portal.use")
    t = await the_tdr(db, ctx, tdr_no)
    if not t.code:
        raise bad_request("There is nothing to print yet.")
    return {"documentNo": t.tdr_no, "code": t.code, "issuedOn": t.issued_on, "validUntil": None, "caseNo": t.from_no, "person": t.holder, "firm": None, "address": None, "wardNumber": ward_number(await wards_of(db, ctx.tenant_id), t.ward_id), "surveyNo": None, "upin": None, "areaSqm": None, "plot": None,
            "title": "Certificate of transferable development rights", "titleTe": "బదిలీ చేయదగిన అభివృద్ధి హక్కుల పత్రం", "says": f"The holder may add {told(t.rights_sqm)} of built-up area to a building where the rules allow it, use it to pay a part of development charges, or transfer it.",
            "rows": [row("Earned by", WHY[t.why][0], "కారణం"), row("Land given up", told(t.land_sqm), "ఇచ్చిన భూమి"), row("Rights", told(t.rights_sqm), "హక్కులు"), row(f"Left on {day_text(today())}", told(t.left_sqm), "మిగిలినవి"), row("Value of the land", f"{inr(t.land_value)} a sq m" if t.land_value else None, "భూమి విలువ")],
            "signedBy": t.issued_by, "notes": ["What is left changes when a part is used or sold. Scan the code for today's balance.", "A transfer counts only when the city has issued the buyer's own certificate."]}

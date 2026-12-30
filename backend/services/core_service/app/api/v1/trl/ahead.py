"""
Years ahead (SRS TRL-FR-007): a low-risk licence that renews by itself on the trader's standing word, and later years paid for in one payment. Money for a later year
is an advance until that year starts; `start_years` then bills the year against it, and `refund_ahead` gives back what a closed trade will not use. The options the
Commissioner sets (renewing, reminders, GST and the vending certificate's fee) are kept here too, each from a date.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, local_day, today
from app.core.trl_calc import FeeError, licence_year_of, working_json, year_end, year_label, year_start  # noqa: F401
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlEstablishment, TrlLedger, TrlLicenceYear, TrlSetting, TrlTradeCategory
from app.db.trl_more_models import TrlAutoRenewal, TrlAutoYear, TrlPrepaidYear
from app.schemas.trl_more import AutoRenewIn, OptionsIn

from .common import TrlContext, account_head, audit, get_setting, renewal_settings, trl_context

router = APIRouter()


def _rs(amount: Any) -> str:
    amount = Decimal(str(amount or 0))
    return f"₹{amount:,.0f}" if amount == amount.to_integral_value() else f"₹{amount:,.2f}"


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


async def _held(db: AsyncSession, est_id: str) -> List[TrlPrepaidYear]:
    return list((await db.execute(select(TrlPrepaidYear).where(TrlPrepaidYear.establishment_id == est_id, TrlPrepaidYear.state == "HELD").order_by(TrlPrepaidYear.year).with_for_update())).scalars().all())


async def refund_ahead(db: AsyncSession, est: TrlEstablishment, actor: str, reference: str) -> str:
    """The years paid ahead of a licence that has ended become a refund payable, which Finance pays. Says so, or nothing."""
    rows = await _held(db, est.id)
    total = sum((Decimal(str(r.fee)) + Decimal(str(r.gst)) for r in rows), Decimal("0"))
    if total <= 0:
        return ""
    for r in rows:
        r.state = "REFUNDED"
    db.add(TrlLedger(tenant_id=est.tenant_id, establishment_id=est.id, ward_id=est.ward_id, entry_date=today(), created_by=actor, reference_no=reference, txn_type="REFUND", component="REFUND",
                     bucket="ADVANCE", account_head=await account_head(db, est.tenant_id, "REFUND"), amount=total,
                     narration=f"Refund to {est.owner_name} of the years paid ahead ({', '.join(year_label(r.year) for r in rows)}), {est.licence_no}"))
    return f" {_rs(total)} paid ahead for {', '.join(year_label(r.year) for r in rows)} is refunded to {est.owner_name}; Finance pays it."


async def start_years(db: AsyncSession, tenant_id: str, now: datetime.date) -> int:
    """Bills each prepaid year that has started against the money held for it."""
    year = licence_year_of(now)
    rows = (await db.execute(select(TrlPrepaidYear).where(TrlPrepaidYear.tenant_id == tenant_id, TrlPrepaidYear.state == "HELD", TrlPrepaidYear.year <= year).order_by(TrlPrepaidYear.year).with_for_update())).scalars().all()
    for p in rows:
        est = await db.get(TrlEstablishment, p.establishment_id)
        row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == p.year))
        if row is None:
            row = TrlLicenceYear(tenant_id=tenant_id, establishment_id=est.id, year=p.year)
            db.add(row)
        row.outcome, row.fee, row.late_percent, row.late_fee, row.paid = "ON_TIME", p.fee, 0, 0, p.fee
        row.paid_on, row.receipt_no, row.pay_mode, row.schedule_id, row.working_json = local_day(p.created_at), p.receipt_no, p.pay_mode, p.schedule_id, p.working_json
        common = dict(tenant_id=tenant_id, establishment_id=est.id, ward_id=est.ward_id, entry_date=now, created_by="system", reference_no=p.receipt_no)
        fee, gst = Decimal(str(p.fee)), Decimal(str(p.gst))
        parts = [("LICENCE_FEE", fee, f"Licence fee for {year_label(p.year)}, {est.name}")] + ([("GST", gst, f"GST on the licence fee for {year_label(p.year)}, {est.name}")] if gst > 0 else [])
        for component, amount, text in parts:
            head = await account_head(db, tenant_id, component)
            db.add(TrlLedger(**common, txn_type="DEMAND", component=component, bucket="CURRENT", account_head=head, amount=amount, narration=text))
            db.add(TrlLedger(**common, txn_type="TRANSFER", component=component, bucket="CURRENT", account_head=head, amount=-amount, narration=f"Met from what was paid ahead, {est.licence_no}"))
        db.add(TrlLedger(**common, txn_type="TRANSFER", component="ADVANCE", bucket="ADVANCE", account_head=await account_head(db, tenant_id, "ADVANCE"), amount=fee + gst,
                         narration=f"Paid ahead, now used for {year_label(p.year)}, {est.licence_no}"))
        p.state = "USED"
    return len(rows)


# ------------------------------------------------------------------------------------------------
# Renewing by itself
# ------------------------------------------------------------------------------------------------

async def may_renew_itself(db: AsyncSession, est: TrlEstablishment, settings: Optional[Dict] = None) -> bool:
    s = settings or await renewal_settings(db, est.tenant_id)
    if not s.get("autoRenewal"):
        return False
    risk = await db.scalar(select(TrlTradeCategory.risk).where(TrlTradeCategory.id == est.category_id))
    return risk in (s.get("forRisks") or [])


async def ahead_view(db: AsyncSession, est: TrlEstablishment) -> Dict[str, Any]:
    """For the trader and the officer: whether it renews by itself, a year waiting for its fee, and the years already paid for."""
    word = await db.scalar(select(TrlAutoRenewal).where(TrlAutoRenewal.establishment_id == est.id))
    owed = await db.scalar(select(TrlAutoYear).where(TrlAutoYear.establishment_id == est.id, TrlAutoYear.state == "DUE"))
    paid = (await db.execute(select(TrlPrepaidYear).where(TrlPrepaidYear.establishment_id == est.id, TrlPrepaidYear.state == "HELD").order_by(TrlPrepaidYear.year))).scalars().all()
    return {"auto": {"offered": est.status == "IN_FORCE" and await may_renew_itself(db, est), "on": bool(word and word.is_on), "since": word.agreed_on if word and word.is_on else None},
            "payBy": owed.pay_by if owed else None, "paidAhead": [{"yearLabel": year_label(p.year), "fee": float(p.fee + p.gst), "receiptNo": p.receipt_no} for p in paid]}


@router.post("/portal/licences/{licence_no}/auto-renewal")
async def set_auto_renewal(licence_no: str, payload: AutoRenewIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The trader says that nothing changes from year to year, and the licence renews by itself; or takes that word back."""
    ctx.require("portal.use")
    from .changes import own_licence
    est = await own_licence(db, ctx, licence_no, lock=True)
    s = await renewal_settings(db, ctx.tenant_id)
    if payload.on and not await may_renew_itself(db, est, s):
        raise conflict("This licence is renewed by hand each year." if s.get("autoRenewal") else "The city does not renew licences by itself yet.")
    if payload.on and est.status != "IN_FORCE":
        raise conflict("Renew the licence first. After that it can renew by itself.")
    word = await db.scalar(select(TrlAutoRenewal).where(TrlAutoRenewal.establishment_id == est.id))
    if word is None:
        word = TrlAutoRenewal(tenant_id=ctx.tenant_id, establishment_id=est.id, is_on=False, agreed_by=ctx.username, agreed_on=today())
        db.add(word)
    if payload.on:
        word.is_on, word.agreed_by, word.agreed_on, word.stopped_on = True, ctx.username, today(), None
    else:
        word.is_on, word.stopped_on = False, today()
    audit(db, ctx, "AUTO_RENEWAL", "establishment", est.id, None, {"on": payload.on})
    await db.flush()
    view = await ahead_view(db, est)
    await db.commit()
    return {**view, "message": (f"{est.name} renews by itself from {_day(est.valid_to + datetime.timedelta(days=1))}. Pay the year's fee within {s['autoPayDays']} days of that and there is no late fee."
                                if payload.on else f"{est.name} no longer renews by itself. Renew it before {_day(est.valid_to)}.")}


async def end_year(db: AsyncSession, est: TrlEstablishment, year: int) -> None:
    """The licence was not renewed for `year`: the register shows it, with the fee it would have paid."""
    from .publish import publish
    from .renewals import year_fee
    est.status, est.valid_to = "NOT_RENEWED", year_end(year - 1)
    if await db.scalar(select(TrlLicenceYear.id).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == year)) is None:
        try:
            fee, working, schedule = await year_fee(db, est, year)
        except FeeError:
            fee, working, schedule = Decimal("0"), None, None
        db.add(TrlLicenceYear(tenant_id=est.tenant_id, establishment_id=est.id, year=year, outcome="NOT_RENEWED", fee=fee, late_percent=0, late_fee=0, paid=0,
                              schedule_id=schedule.id if schedule else None, working_json=dumps(working) if working else None))
    await publish(db, est, "system", "ENDED")


async def turn_of_year(db: AsyncSession, tenant_id: str, now: datetime.date) -> Dict[str, int]:
    """Licences whose last day has passed: carried on where the trader gave their word, else not renewed. Then those whose fee did not come in time."""
    s, year = await renewal_settings(db, tenant_id), licence_year_of(now)
    out = {"renewed": 0, "ended": 0, "lapsed": 0}
    over = (await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id, TrlEstablishment.status == "IN_FORCE", TrlEstablishment.valid_to < now).order_by(TrlEstablishment.licence_no).with_for_update())).scalars().all()
    from .publish import publish
    for est in over:
        word = await db.scalar(select(TrlAutoRenewal).where(TrlAutoRenewal.establishment_id == est.id, TrlAutoRenewal.is_on.is_(True)))
        seen = await db.scalar(select(TrlAutoYear.id).where(TrlAutoYear.establishment_id == est.id, TrlAutoYear.year == year))
        if word is not None and seen is None and est.valid_to == year_end(year - 1) and await may_renew_itself(db, est, s):
            est.valid_to = year_end(year)
            db.add(TrlAutoYear(tenant_id=tenant_id, establishment_id=est.id, year=year, pay_by=now + datetime.timedelta(days=int(s["autoPayDays"]))))
            await publish(db, est, "system", "RENEWED")
            out["renewed"] += 1
        else:
            await end_year(db, est, year)
            out["ended"] += 1
    for a in (await db.execute(select(TrlAutoYear).where(TrlAutoYear.tenant_id == tenant_id, TrlAutoYear.state == "DUE", TrlAutoYear.pay_by < now).with_for_update())).scalars().all():
        a.state = "LAPSED"
        est = await db.get(TrlEstablishment, a.establishment_id)
        if est.status == "IN_FORCE":
            await end_year(db, est, a.year)
            out["lapsed"] += 1
    return out


# ------------------------------------------------------------------------------------------------
# The options the Commissioner sets
# ------------------------------------------------------------------------------------------------

GST_ROWS = [("components", "LICENCE_FEE", "Trade licence fee"), ("components", "TEMPORARY_FEE", "Temporary licence fee"), ("components", "VENDING_RENEWAL", "Renewing a certificate of vending"),
            ("parts", "TOWER", "Licence for a telecom tower or antenna"), ("parts", "HOARDING", "Licence for a hoarding on a roof")]


async def options_view(db: AsyncSession, ctx: TrlContext) -> Dict[str, Any]:
    s, gst, vend = await renewal_settings(db, ctx.tenant_id), await get_setting(db, ctx.tenant_id, "gst"), await get_setting(db, ctx.tenant_id, "vending.renewal")
    keys = ("renewal", "gst", "vending.renewal")
    coming = (await db.execute(select(TrlSetting).where(TrlSetting.tenant_id == ctx.tenant_id, TrlSetting.key.in_(keys), TrlSetting.effective_from > today()).order_by(TrlSetting.effective_from))).scalars().all()
    last = await db.scalar(select(TrlSetting).where(TrlSetting.tenant_id == ctx.tenant_id, TrlSetting.key.in_(keys)).order_by(TrlSetting.created_at.desc()).limit(1))
    return {"autoRenewal": bool(s["autoRenewal"]), "maxYears": int(s["maxYears"]), "forRisks": s["forRisks"], "remindDays": sorted((int(d) for d in s["remindDays"]), reverse=True), "autoPayDays": int(s["autoPayDays"]),
            "gst": [{"code": code, "name": name, "percent": float((gst.get(group) or {}).get(code) or 0)} for group, code, name in GST_ROWS],
            "vendingFee": float(vend["fee"]), "startsOn": coming[0].effective_from if coming else None,
            "lastChange": {"on": last.effective_from, "reason": last.reason} if last and last.reason else None, "canChange": ctx.can("options.manage")}


@router.get("/options")
async def get_options(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """How renewals work, the GST on each fee and what renewing a certificate of vending costs."""
    ctx.require("options.view")
    return await options_view(db, ctx)


@router.post("/options")
async def save_options(payload: OptionsIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("options.manage")
    if payload.effective_from < today():
        raise bad_request("The change can start today or later.")
    known = {code: group for group, code, _ in GST_ROWS}
    if any(c not in known for c in payload.gst) or any(p < 0 or p > 28 for p in payload.gst.values()):
        raise bad_request("GST is between 0 and 28 percent, on one of the fees listed.")
    if any(d < 1 or d > 180 for d in payload.remind_days):
        raise bad_request("Reminders go out 1 to 180 days before the licence ends.")
    gst, vend = await get_setting(db, ctx.tenant_id, "gst"), await get_setting(db, ctx.tenant_id, "vending.renewal")
    for code, percent in payload.gst.items():
        gst.setdefault(known[code], {})[code] = float(percent)
    new = {"renewal": {**await renewal_settings(db, ctx.tenant_id), "autoRenewal": payload.auto_renewal, "maxYears": payload.max_years, "remindDays": sorted(set(payload.remind_days), reverse=True), "autoPayDays": payload.auto_pay_days},
           "gst": gst, "vending.renewal": {**vend, "fee": float(payload.vending_fee), "source": "COUNCIL"}}
    for key, value in new.items():
        db.add(TrlSetting(tenant_id=ctx.tenant_id, key=key, value_json=dumps(value), effective_from=payload.effective_from, reason=payload.reason.strip(), created_by=ctx.username))
    audit(db, ctx, "OPTIONS", "setting", None, None, new)
    await db.commit()
    return {**await options_view(db, ctx), "message": "Saved, in force from today." if payload.effective_from == today() else f"Saved. It starts on {_day(payload.effective_from)}."}

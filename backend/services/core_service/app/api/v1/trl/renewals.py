"""
The renewal season (TRL-T06, T07): every licence ends on 31 March and is renewed for the next licence year, on time before
1 April and with a late fee after it. This is the season in figures and day by day, the trades not renewed and what they
owe, the renewal notices, renewing (online by the trader, or at the licensing counter), and the counter's day-end close of
its cash, which the cashier checks before Finance banks it.
"""
import datetime
import json
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import document_code
from app.core.trl_calc import (
    FeeError, concession_applies, late_percent, licence_year_of, renewal_opens, renewal_year, rupees, work_out, working_json, year_end,
    year_label, year_start,
)
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlDayClose, TrlEstablishment, TrlInspection, TrlLedger, TrlLicenceYear, TrlNotice, TrlReceipt, TrlTradeCategory, TrlTradeClass
from app.db.trl_more_models import TrlAutoYear, TrlPrepaidYear
from app.schemas.trl import CounterPayIn, DayCloseIn, DayCloseVerifyIn

from .common import TrlContext, account_head, audit, channel_text, get_setting, gst_on_fee, renewal_settings, new_notice_no, new_receipt_no, person_name, trl_context
from .fees import schedule_on

router = APIRouter()
PAY_WORDS = {"UPI": "by UPI", "CARD": "by card", "NETBANKING": "by net banking", "CASH": "in cash at the counter"}


def _rs(amount) -> str:
    return f"₹{int(Decimal(str(amount or 0))):,}"


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


# ------------------------------------------------------------------------------------------------
# What renewing costs, and renewing
# ------------------------------------------------------------------------------------------------

async def renewal_quote(db: AsyncSession, est: TrlEstablishment, on: Optional[datetime.date] = None) -> Dict:
    """
    What renewing this licence costs today: the year it renews for, the year's fee and its working, and the late fee. A licence
    that cannot be renewed today says why.
    """
    on = on or today()
    settings = await renewal_settings(db, est.tenant_id)
    # a licence that renewed by itself has its fee to pay until its last date
    owed = await db.scalar(select(TrlAutoYear).where(TrlAutoYear.establishment_id == est.id, TrlAutoYear.state == "DUE")) if est.status == "IN_FORCE" else None
    year = owed.year if owed else renewal_year(est.status, est.valid_to, on, settings.get("opensOn") or "01-01")
    if year is None:
        if est.status == "IN_FORCE":
            opens = renewal_opens(licence_year_of(on) + 1, settings.get("opensOn") or "01-01")
            return {"canRenew": False, "reason": f"In force to {_day(est.valid_to)}. Renewals for next year open on {_day(opens)}.", "opensOn": opens}
        return {"canRenew": False, "reason": "This licence is not in force, so it cannot be renewed. Apply for a new licence instead."}
    from app.api.v1.fnc import fire_stop
    stop = await fire_stop(db, est)
    if stop:
        return {"canRenew": False, "reason": stop}
    try:
        fee, working, schedule = await year_fee(db, est, year)
    except FeeError as e:
        return {"canRenew": False, "reason": str(e)}
    rules = loads(schedule.rules_json, {})
    percent = 0 if owed and on <= owed.pay_by else late_percent(rules, year, on)
    late = rupees(fee * percent / 100)
    kind = await _spot_kind(db, est)
    gst_percent, gst = await gst_on_fee(db, est.tenant_id, "LICENCE_FEE", fee, kind)
    total = fee + late + gst
    # several years in one payment, for the risks the city allows; each later year at the fee known today
    ahead, choices = [], [{"years": 1, "total": float(total), "validTo": year_end(year)}]
    cat = await db.get(TrlTradeCategory, est.category_id)
    if cat is not None and cat.risk in (settings.get("forRisks") or []):
        try:
            for later in range(year + 1, year + int(settings.get("maxYears") or 1)):
                f, w, sch = await year_fee(db, est, later)
                tax = (await gst_on_fee(db, est.tenant_id, "LICENCE_FEE", f, kind))[1]
                ahead.append({"year": later, "yearLabel": year_label(later), "fee": float(f), "gst": float(tax), "working": w, "scheduleId": sch.id})
                choices.append({"years": len(ahead) + 1, "total": float(total + sum((Decimal(str(a["fee"])) + Decimal(str(a["gst"])) for a in ahead), Decimal("0"))), "validTo": year_end(later)})
        except FeeError:
            pass
    return {"canRenew": True, "year": year, "yearLabel": year_label(year), "fee": float(fee), "latePercent": percent, "lateFee": float(late),
            "gst": float(gst), "gstPercent": float(gst_percent), "total": float(total), "working": working, "validTo": year_end(year), "scheduleId": schedule.id,
            "ahead": ahead, "choices": choices, "payBy": owed.pay_by if owed else None,
            "schedule": {"reference": schedule.reference, "source": schedule.source}, "lateSteps": rules.get("lateSteps") or []}


async def _spot_kind(db: AsyncSession, est: TrlEstablishment) -> Optional[str]:
    from .publish import spot_of
    spot = await spot_of(db, est.id)
    return spot.kind if spot else None


async def year_fee(db: AsyncSession, est: TrlEstablishment, year: int):
    """(fee, its working, the schedule) of one licence year: as already billed, or worked out on the rates in force when it starts."""
    schedule = await schedule_on(db, est.tenant_id, year_start(year))
    if schedule is None:
        raise FeeError("No fee schedule covers that licence year.")
    row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == year))
    if row is not None and row.fee and row.working_json:
        return rupees(row.fee), loads(row.working_json, {}), schedule
    cat = await db.get(TrlTradeCategory, est.category_id)
    cls = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == est.tenant_id, TrlTradeClass.code == cat.class_code))
    rules = loads(schedule.rules_json, {})
    w = work_out(rules, cls.basis, cls.code, area=est.area_sqft, width=est.road_width_ft, units=est.units, concession=concession_applies(rules, est.is_msme, est.first_year, year))
    return w["total"], working_json(w), schedule


async def renew(db: AsyncSession, est: TrlEstablishment, *, actor: str, mode: str, channel: str, idempotency_key: str,
                gateway_txn_id: Optional[str] = None, years: int = 1) -> Dict:
    """
    Takes the renewal fee and renews the licence the same moment: the receipt, the fee and any late fee billed and paid in the
    ledger (for Finance), and the licence year. Paying twice with the same key gives the first receipt back.
    """
    earlier = await db.scalar(select(TrlReceipt).where(TrlReceipt.tenant_id == est.tenant_id, TrlReceipt.idempotency_key == idempotency_key))
    if earlier is not None:
        if earlier.establishment_id != est.id:
            raise conflict("This payment reference belongs to another licence.")
        return {"receiptNo": earlier.receipt_no, "licenceNo": est.licence_no, "amount": float(earlier.amount), "paidOn": earlier.receipt_date,
                "mode": earlier.payment_mode, "validTo": est.valid_to}
    if mode not in PAY_WORDS:
        raise bad_request("Choose how the fee is paid.")
    quote = await renewal_quote(db, est)
    if not quote["canRenew"]:
        raise conflict(quote["reason"])
    if years > len(quote["choices"]):
        raise bad_request("This licence can be renewed for one year at a time." if len(quote["choices"]) == 1 else f"This licence can be renewed for at most {len(quote['choices'])} years together.")
    now, year = today(), quote["year"]
    fee, late, gst = Decimal(str(quote["fee"])), Decimal(str(quote["lateFee"])), Decimal(str(quote["gst"]))
    later = quote["ahead"][:years - 1]
    held = sum((Decimal(str(a["fee"])) + Decimal(str(a["gst"])) for a in later), Decimal("0"))
    total = fee + late + gst + held
    receipt_no = await new_receipt_no(db, est.tenant_id, licence_year_of(now))
    receipt = TrlReceipt(tenant_id=est.tenant_id, receipt_no=receipt_no, establishment_id=est.id, ward_id=est.ward_id, amount=total,
                         payment_mode=mode, channel=channel, gateway_txn_id=gateway_txn_id, idempotency_key=idempotency_key,
                         payer_name=est.owner_name, payer_mobile=est.owner_mobile,
                         allocation_json=json.dumps({"LICENCE_FEE": float(fee), "LATE_FEE": float(late), **({"GST": float(gst)} if gst else {}), **({"ADVANCE": float(held)} if held else {})}),
                         verification_code=document_code("TRL_RECEIPT", receipt_no, total), collected_by=actor, receipt_date=now)
    db.add(receipt)
    await db.flush()
    row = await db.scalar(select(TrlLicenceYear).where(TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == year))
    if row is None:
        row = TrlLicenceYear(tenant_id=est.tenant_id, establishment_id=est.id, year=year)
        db.add(row)
    row.outcome = "LATE" if late > 0 else "ON_TIME"
    row.fee, row.late_percent, row.late_fee, row.paid = fee, quote["latePercent"], late, fee + late
    row.paid_on, row.receipt_no, row.pay_mode, row.schedule_id = now, receipt_no, mode, quote["scheduleId"]
    row.working_json = json.dumps(quote["working"])
    est.status, est.valid_to = "IN_FORCE", year_end(year + len(later))
    for a in later:
        db.add(TrlPrepaidYear(tenant_id=est.tenant_id, establishment_id=est.id, year=a["year"], fee=Decimal(str(a["fee"])), gst=Decimal(str(a["gst"])), working_json=json.dumps(a["working"]),
                              schedule_id=a["scheduleId"], receipt_no=receipt_no, pay_mode=mode))
    owed = await db.scalar(select(TrlAutoYear).where(TrlAutoYear.establishment_id == est.id, TrlAutoYear.year == year))
    if owed is not None:
        owed.state = "PAID"
    # a drive visit set because the licence was not renewed is no longer needed
    for visit in (await db.execute(select(TrlInspection).where(TrlInspection.establishment_id == est.id, TrlInspection.status == "DUE",
                                                               TrlInspection.kind == "DRIVE_LAPSED"))).scalars().all():
        visit.status = "CANCELLED"

    common = dict(tenant_id=est.tenant_id, establishment_id=est.id, ward_id=est.ward_id, entry_date=now, created_by=actor)
    fee_head, late_head = await account_head(db, est.tenant_id, "LICENCE_FEE"), await account_head(db, est.tenant_id, "LATE_FEE")
    db.add(TrlLedger(**common, txn_type="DEMAND", component="LICENCE_FEE", bucket="CURRENT", account_head=fee_head, amount=fee,
                     reference_no=est.licence_no, narration=f"Licence fee for {year_label(year)}, {est.name}"))
    db.add(TrlLedger(**common, txn_type="PAYMENT", component="LICENCE_FEE", bucket="CURRENT", account_head=fee_head, amount=-fee,
                     payment_mode=mode, receipt_id=receipt.id, reference_no=receipt_no, narration=f"Renewal paid {PAY_WORDS[mode]}, {est.licence_no}"))
    if late > 0:
        db.add(TrlLedger(**common, txn_type="PENALTY", component="LATE_FEE", bucket="PENALTY", account_head=late_head, amount=late,
                         reference_no=est.licence_no, narration=f"Late fee of {quote['latePercent']}% for {year_label(year)}, {est.name}"))
        db.add(TrlLedger(**common, txn_type="PAYMENT", component="LATE_FEE", bucket="PENALTY", account_head=late_head, amount=-late,
                         payment_mode=mode, receipt_id=receipt.id, reference_no=receipt_no, narration=f"Late fee paid {PAY_WORDS[mode]}, {est.licence_no}"))
    if gst > 0:
        head = await account_head(db, est.tenant_id, "GST")
        db.add(TrlLedger(**common, txn_type="DEMAND", component="GST", bucket="CURRENT", account_head=head, amount=gst, reference_no=est.licence_no, narration=f"GST of {quote['gstPercent']:g}% on the licence fee, {est.name}"))
        db.add(TrlLedger(**common, txn_type="PAYMENT", component="GST", bucket="CURRENT", account_head=head, amount=-gst, payment_mode=mode, receipt_id=receipt.id, reference_no=receipt_no,
                         narration=f"GST paid {PAY_WORDS[mode]}, {est.licence_no}"))
    if held > 0:
        db.add(TrlLedger(**common, txn_type="PAYMENT", component="ADVANCE", bucket="ADVANCE", account_head=await account_head(db, est.tenant_id, "ADVANCE"), amount=-held, payment_mode=mode, receipt_id=receipt.id,
                         reference_no=receipt_no, narration=f"Paid ahead for {', '.join(a['yearLabel'] for a in later)}, {est.licence_no}"))
    from .publish import publish
    await publish(db, est, actor, "RENEWED")
    return {"receiptNo": receipt_no, "licenceNo": est.licence_no, "amount": float(total), "fee": float(fee), "lateFee": float(late), "gst": float(gst), "ahead": float(held), "years": years,
            "latePercent": quote["latePercent"], "paidOn": now, "mode": mode, "validTo": est.valid_to, "yearLabel": year_label(year)}


async def _est(db: AsyncSession, tenant_id: str, licence_no: str, *, lock: bool = False) -> TrlEstablishment:
    stmt = select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id, func.upper(TrlEstablishment.licence_no) == licence_no.strip().upper())
    if lock:
        stmt = stmt.with_for_update()
    est = await db.scalar(stmt)
    if est is None:
        raise not_found(f"No trade holds licence {licence_no}.")
    return est


@router.get("/establishments/{licence_no}/renewal")
async def counter_quote(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What renewing this licence costs today, for the counter."""
    ctx.require("register.view")
    return await renewal_quote(db, await _est(db, ctx.tenant_id, licence_no))


@router.post("/establishments/{licence_no}/renew")
async def renew_at_counter(licence_no: str, payload: CounterPayIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Renews a licence at the licensing counter. Cash goes into the officer's day-end close; UPI and card settle online."""
    ctx.require("counter.collect")
    if payload.mode not in await get_setting(db, ctx.tenant_id, "counter.modes"):
        raise bad_request("The counter does not take that way of paying.")
    est = await _est(db, ctx.tenant_id, licence_no, lock=True)
    result = await renew(db, est, actor=ctx.username, mode=payload.mode, channel="COUNTER", idempotency_key=payload.idempotency_key, years=payload.years)
    audit(db, ctx, "RENEW", "establishment", est.id, None, result)
    await db.commit()
    return result


# ------------------------------------------------------------------------------------------------
# The season in figures and day by day
# ------------------------------------------------------------------------------------------------

async def _late_now(db: AsyncSession, tenant_id: str, year: int, on: datetime.date) -> int:
    schedule = await schedule_on(db, tenant_id, year_start(year))
    return late_percent(loads(schedule.rules_json, {}), year, on) if schedule else 0


@router.get("/renewals/summary")
async def season_summary(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """This year's renewal season: how many licences ended, how many renewed and when, what the rest owe, and next season."""
    ctx.require("renewals.view")
    now = today()
    year = licence_year_of(now)
    Y, E = TrlLicenceYear, TrlEstablishment
    rows = (await db.execute(select(Y.outcome, Y.late_percent, func.count(Y.id)).where(Y.tenant_id == ctx.tenant_id, Y.year == year)
                             .group_by(Y.outcome, Y.late_percent))).all()
    by_late: Dict[int, int] = {}
    counts = {"NEW": 0, "ON_TIME": 0, "LATE": 0, "NOT_RENEWED": 0}
    for outcome, pct, n in rows:
        counts[outcome] = counts.get(outcome, 0) + n
        if outcome == "LATE":
            by_late[pct] = by_late.get(pct, 0) + n
    pct_now = await _late_now(db, ctx.tenant_id, year, now)
    owed_fee = await db.scalar(select(func.coalesce(func.sum(Y.fee), 0)).join(E, E.id == Y.establishment_id)
                               .where(Y.tenant_id == ctx.tenant_id, Y.year == year, E.status == "NOT_RENEWED")) or 0
    not_renewed = await db.scalar(select(func.count(E.id)).where(E.tenant_id == ctx.tenant_id, E.status == "NOT_RENEWED")) or 0
    at_once = await db.scalar(select(func.count(Y.id)).join(E, E.id == Y.establishment_id).join(TrlTradeCategory, TrlTradeCategory.id == E.category_id)
                              .where(Y.tenant_id == ctx.tenant_id, Y.year == year, Y.outcome == "NEW", TrlTradeCategory.is_general.is_(True))) or 0
    ends = await db.scalar(select(func.count(E.id)).where(E.tenant_id == ctx.tenant_id, E.status == "IN_FORCE", E.valid_to == year_end(year))) or 0
    low_on_time = await db.scalar(select(func.count(E.id)).join(TrlTradeCategory, TrlTradeCategory.id == E.category_id)
                                  .join(Y, and_(Y.establishment_id == E.id, Y.year == year))
                                  .where(E.tenant_id == ctx.tenant_id, E.status == "IN_FORCE", TrlTradeCategory.risk == "LOW", Y.outcome == "ON_TIME")) or 0
    no_mobile = await db.scalar(select(func.count(E.id)).where(E.tenant_id == ctx.tenant_id, E.status == "IN_FORCE",
                                                               or_(E.owner_mobile.is_(None), E.owner_mobile == ""))) or 0
    notices = (await db.execute(select(func.max(TrlNotice.issued_on), func.count(TrlNotice.id)).where(
        TrlNotice.tenant_id == ctx.tenant_id, TrlNotice.kind == "RENEWAL", TrlNotice.issued_on >= year_start(year)))).one()
    settings = await renewal_settings(db, ctx.tenant_id)
    schedule = await schedule_on(db, ctx.tenant_id, year_start(year))
    steps = (loads(schedule.rules_json, {}) if schedule else {}).get("lateSteps") or []
    owed = rupees(Decimal(str(owed_fee)) * (100 + pct_now) / 100)
    return {
        "year": year, "yearLabel": year_label(year), "today": now, "ended": counts["ON_TIME"] + counts["LATE"] + counts["NOT_RENEWED"],
        "renewed": counts["ON_TIME"] + counts["LATE"], "onTime": counts["ON_TIME"], "late": [{"percent": p, "count": n} for p, n in sorted(by_late.items())],
        "notRenewed": not_renewed, "owed": float(owed), "latePercentNow": pct_now, "newThisYear": counts["NEW"], "newAtOnce": at_once,
        "seasonOpened": renewal_opens(year, settings.get("opensOn") or "01-01"), "yearStarts": year_start(year), "yearEnds": year_end(year),
        "lateSteps": [{"from": s["from"], "percent": s["percent"]} for s in steps],
        "next": {"yearLabel": year_label(year + 1), "opensOn": renewal_opens(year + 1, settings.get("opensOn") or "01-01"), "ending": ends,
                 "lowRiskOnTime": low_on_time, "noMobile": no_mobile, "autoRenewal": bool(settings.get("autoRenewal"))},
        "noticesSentOn": notices[0], "noticesSent": notices[1] or 0, "noticeReplyDays": settings.get("noticeReplyDays") or 15,
    }


@router.get("/renewals/curve")
async def season_curve(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Renewals for this year, added up day by day from the day the season opened to today, for the season chart."""
    ctx.require("renewals.view")
    now = today()
    year = licence_year_of(now)
    settings = await renewal_settings(db, ctx.tenant_id)
    start = renewal_opens(year, settings.get("opensOn") or "01-01")
    Y = TrlLicenceYear
    per_day = dict((await db.execute(select(Y.paid_on, func.count(Y.id)).where(Y.tenant_id == ctx.tenant_id, Y.year == year,
                                                                               Y.outcome.in_(["ON_TIME", "LATE"]), Y.paid_on.is_not(None))
                                     .group_by(Y.paid_on))).all())
    before = sum(n for d, n in per_day.items() if d < start)
    points: List[Dict] = []
    total, day = before, start
    while day <= now:
        n = per_day.get(day, 0)
        total += n
        points.append({"date": day, "count": total, "that": n})
        day += datetime.timedelta(days=1)
    return {"from": start, "to": now, "points": points}


@router.get("/renewals")
async def not_renewed(search: Optional[str] = Query(None), ward_id: Optional[str] = Query(None, alias="wardId"), skip: int = Query(0, ge=0),
                      limit: int = Query(50, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Trades whose licence ended and was not renewed, largest amount owed first, with the last notice each was sent."""
    ctx.require("renewals.view")
    now = today()
    year = licence_year_of(now)
    E, Y = TrlEstablishment, TrlLicenceYear
    stmt = (select(E, Y, Ward).join(Y, and_(Y.establishment_id == E.id, Y.year == year)).outerjoin(Ward, Ward.id == E.ward_id)
            .where(E.tenant_id == ctx.tenant_id, E.status == "NOT_RENEWED"))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(E.name.ilike(like), E.owner_name.ilike(like), E.licence_no.ilike(like), E.road_name.ilike(like), Ward.ward_name.ilike(like)))
    if ward_id:
        stmt = stmt.where(E.ward_id == ward_id)
    rows, total = await paginate(db, stmt.order_by(Y.fee.desc(), E.licence_no), skip, limit)
    pct = await _late_now(db, ctx.tenant_id, year, now)
    ids = [e.id for e, _, _ in rows]
    last: Dict[str, TrlNotice] = {}
    if ids:
        for n in (await db.execute(select(TrlNotice).where(TrlNotice.establishment_id.in_(ids), TrlNotice.kind == "RENEWAL")
                                   .order_by(TrlNotice.issued_on))).scalars().all():
            last[n.establishment_id] = n
    items = []
    for e, y, ward in rows:
        late = rupees(Decimal(str(y.fee)) * pct / 100)
        n = last.get(e.id)
        items.append({"id": e.id, "licenceNo": e.licence_no, "name": e.name, "owner": e.owner_name, "wardNumber": ward.ward_number if ward else None,
                      "wardName": ward.ward_name if ward else None, "fee": float(y.fee), "latePercent": pct, "lateFee": float(late),
                      "owes": float(rupees(y.fee) + late), "hasMobile": bool(e.owner_mobile), "validTo": e.valid_to,
                      "notice": {"no": n.notice_no, "on": n.issued_on, "channel": n.channel, "channelText": channel_text(n.channel)} if n else None})
    return page(items, total, skip, limit)


async def _notice_targets(db: AsyncSession, tenant_id: str, year: int, now: datetime.date):
    E, Y = TrlEstablishment, TrlLicenceYear
    sent_today = select(TrlNotice.establishment_id).where(TrlNotice.tenant_id == tenant_id, TrlNotice.kind == "RENEWAL", TrlNotice.issued_on == now)
    return (await db.execute(select(E, Y).join(Y, and_(Y.establishment_id == E.id, Y.year == year))
                             .where(E.tenant_id == tenant_id, E.status == "NOT_RENEWED", E.id.notin_(sent_today))
                             .order_by(E.licence_no))).all()


def _notice_text(est: TrlEstablishment, owes: Decimal, pct: int, days: int) -> str:
    late = f", with the {pct}% late fee" if pct else ""
    return (f"Your trade licence {est.licence_no} for {est.name} ended on {_day(est.valid_to)}. Renew within {days} days on the city "
            f"website or at the licensing counter: {_rs(owes)}{late}. If you have closed, tell the licensing section.")


@router.get("/renewals/notices/preview")
async def notices_preview(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Who a round of renewal notices would go to, how, and what one says."""
    ctx.require("renewals.view")
    now = today()
    year = licence_year_of(now)
    targets = await _notice_targets(db, ctx.tenant_id, year, now)
    pct = await _late_now(db, ctx.tenant_id, year, now)
    days = (await renewal_settings(db, ctx.tenant_id)).get("noticeReplyDays") or 15
    owed = sum((rupees(y.fee) + rupees(Decimal(str(y.fee)) * pct / 100) for _, y in targets), Decimal("0"))
    sms = sum(1 for e, _ in targets if e.owner_mobile)
    example = None
    if targets:
        e, y = next(((e, y) for e, y in targets if e.owner_mobile), targets[0])
        example = _notice_text(e, rupees(y.fee) + rupees(Decimal(str(y.fee)) * pct / 100), pct, days)
    return {"count": len(targets), "sms": sms, "post": len(targets) - sms, "owed": float(owed), "latePercent": pct, "replyDays": days, "example": example}


@router.post("/renewals/notices", status_code=201)
async def send_notices(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    A renewal notice to every trade not renewed that has not had one today: by SMS where a mobile is on record, else by post.
    Each notice is kept, with its number and text, on the trade's record. Messages leave through the city's SMS service.
    """
    ctx.require("renewals.notify")
    now = today()
    year = licence_year_of(now)
    targets = await _notice_targets(db, ctx.tenant_id, year, now)
    if not targets:
        raise conflict("Every trade not renewed has had a notice today.")
    pct = await _late_now(db, ctx.tenant_id, year, now)
    days = (await renewal_settings(db, ctx.tenant_id)).get("noticeReplyDays") or 15
    sms = 0
    for est, y in targets:
        owes = rupees(y.fee) + rupees(Decimal(str(y.fee)) * pct / 100)
        channel = "SMS" if est.owner_mobile else "POST"
        sms += channel == "SMS"
        db.add(TrlNotice(tenant_id=ctx.tenant_id, establishment_id=est.id, kind="RENEWAL", notice_no=await new_notice_no(db, ctx.tenant_id, "RENEWAL"),
                         issued_on=now, channel=channel, amount=owes, reply_by=now + datetime.timedelta(days=days),
                         text=_notice_text(est, owes, pct, days), created_by=ctx.username))
    audit(db, ctx, "RENEWAL_NOTICES", "renewals", None, None, {"count": len(targets), "sms": sms})
    await db.commit()
    return {"count": len(targets), "sms": sms, "post": len(targets) - sms, "replyBy": now + datetime.timedelta(days=days)}


# ------------------------------------------------------------------------------------------------
# The counter's day-end close
# ------------------------------------------------------------------------------------------------

def _close_dict(c: TrlDayClose) -> Dict:
    return {"id": c.id, "collector": c.collector, "closeDate": c.close_date, "receiptCount": c.receipt_count, "systemCash": float(c.system_cash),
            "systemNonCash": float(c.system_non_cash), "declaredCash": float(c.declared_cash),
            "receivedCash": float(c.received_cash) if c.received_cash is not None else None,
            "variance": float(c.variance) if c.variance is not None else None, "status": c.status, "verifiedBy": c.verified_by,
            "remark": c.remark, "banked": bool(c.remittance_id)}


async def _closes_with_names(db: AsyncSession, closes: List[TrlDayClose]) -> List[Dict]:
    """Each close as a dict, with the name of the person who took the money."""
    names = {u: await person_name(db, u) for u in {c.collector for c in closes}}
    return [{**_close_dict(c), "collectorName": names[c.collector]} for c in closes]


def _todays_receipts(tenant_id: str, collector: str, on: datetime.date):
    """Every receipt this officer took at the counter today, closed or not."""
    return select(TrlReceipt).where(TrlReceipt.tenant_id == tenant_id, TrlReceipt.collected_by == collector, TrlReceipt.channel == "COUNTER",
                                    TrlReceipt.receipt_date == on, TrlReceipt.status == "VALID")


def _open_receipts(tenant_id: str, collector: str, on: datetime.date):
    return select(TrlReceipt).where(TrlReceipt.tenant_id == tenant_id, TrlReceipt.collected_by == collector, TrlReceipt.channel == "COUNTER",
                                    TrlReceipt.receipt_date == on, TrlReceipt.status == "VALID", TrlReceipt.day_close_id.is_(None))


@router.get("/counter/today")
async def counter_today(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                        ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What this officer has taken at the counter today (the totals count what is not yet closed), and whether the day is closed."""
    ctx.require("counter.collect")
    now = today()
    everything = (await db.execute(_open_receipts(ctx.tenant_id, ctx.username, now))).scalars().all()
    stmt = _todays_receipts(ctx.tenant_id, ctx.username, now)
    if search and search.strip():
        stmt = stmt.where(TrlReceipt.receipt_no.ilike(f"%{search.strip()}%") | TrlReceipt.payer_name.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(TrlReceipt.created_at.desc()), skip, limit)
    licences = {e.id: e.licence_no for e in (await db.execute(select(TrlEstablishment).where(
        TrlEstablishment.id.in_([r.establishment_id for (r,) in rows if r.establishment_id] or [""])))).scalars().all()}
    closed = await db.scalar(select(TrlDayClose).where(TrlDayClose.tenant_id == ctx.tenant_id, TrlDayClose.collector == ctx.username,
                                                       TrlDayClose.close_date == now))
    result = page([{"receiptNo": r.receipt_no, "payer": r.payer_name, "licenceNo": licences.get(r.establishment_id), "amount": float(r.amount),
                    "mode": r.payment_mode, "at": r.created_at.replace(tzinfo=datetime.timezone.utc)} for (r,) in rows], total, skip, limit)
    result.update({"cash": float(sum((r.amount for r in everything if r.payment_mode == "CASH"), Decimal("0"))),
                   "nonCash": float(sum((r.amount for r in everything if r.payment_mode != "CASH"), Decimal("0"))),
                   "count": len(everything), "closed": (await _closes_with_names(db, [closed]))[0] if closed else None, "today": now})
    return result


@router.post("/counter/day-close", status_code=201)
async def close_day(payload: DayCloseIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Closes the officer's counter for the day: the cash they count is set against the cash the receipts say, for the cashier."""
    ctx.require("counter.collect")
    now = today()
    if await db.scalar(select(TrlDayClose.id).where(TrlDayClose.tenant_id == ctx.tenant_id, TrlDayClose.collector == ctx.username,
                                                    TrlDayClose.close_date == now)):
        raise conflict("Your counter is already closed for today.")
    receipts = (await db.execute(_open_receipts(ctx.tenant_id, ctx.username, now))).scalars().all()
    if not receipts:
        raise bad_request("Nothing was taken at your counter today.")
    cash = sum((r.amount for r in receipts if r.payment_mode == "CASH"), Decimal("0"))
    other = sum((r.amount for r in receipts if r.payment_mode != "CASH"), Decimal("0"))
    close = TrlDayClose(tenant_id=ctx.tenant_id, collector=ctx.username, close_date=now, receipt_count=len(receipts), system_cash=cash,
                        system_non_cash=other, declared_cash=payload.declared_cash)
    db.add(close)
    await db.flush()
    for r in receipts:
        r.day_close_id = close.id
    audit(db, ctx, "DAY_CLOSE", "day_close", close.id, None, _close_dict(close))
    await db.commit()
    return (await _closes_with_names(db, [close]))[0]


@router.get("/counter/day-closes")
async def list_day_closes(status: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                          limit: int = Query(20, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Day-end closes of the licensing counter, newest first: the cashier checks those submitted."""
    if not (ctx.can("dayclose.verify") or ctx.can("counter.collect")):
        ctx.require("dayclose.verify")
    D = TrlDayClose
    stmt = select(D).where(D.tenant_id == ctx.tenant_id)
    if not ctx.can("dayclose.verify"):
        stmt = stmt.where(D.collector == ctx.username)
    if status:
        stmt = stmt.where(D.status == status.upper())
    if search and search.strip():
        from app.db.models import User
        named = select(User.username).where(User.full_name.ilike(f"%{search.strip()}%"))
        stmt = stmt.where(D.collector.ilike(f"%{search.strip()}%") | D.collector.in_(named))
    rows, total = await paginate(db, stmt.order_by(D.close_date.desc(), D.created_at.desc()), skip, limit)
    return page(await _closes_with_names(db, [c for (c,) in rows]), total, skip, limit)


@router.post("/counter/day-closes/{close_id}/verify")
async def verify_day_close(close_id: str, payload: DayCloseVerifyIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The cashier counts the cash handed over; a shortfall is recorded against the close. Finance then banks it (FIN-F10)."""
    ctx.require("dayclose.verify")
    close = await db.scalar(select(TrlDayClose).where(TrlDayClose.tenant_id == ctx.tenant_id, TrlDayClose.id == close_id).with_for_update())
    if close is None:
        raise not_found("No such day-end close.")
    if close.status != "SUBMITTED":
        raise conflict("This close is already checked.")
    if close.collector == ctx.username:
        raise conflict("A close is checked by someone other than the person who took the money.")
    close.received_cash = payload.received_cash
    close.variance = payload.received_cash - close.system_cash
    close.status, close.verified_by, close.verified_at, close.remark = "VERIFIED", ctx.username, utcnow(), payload.remark
    audit(db, ctx, "DAY_CLOSE_VERIFY", "day_close", close.id, None, _close_dict(close))
    await db.commit()
    return (await _closes_with_names(db, [close]))[0]

"""
Street vending fees (SRS UCH-FR-016): by the month for a vendor with a spot, by the day in time-shared markets, collected in the street, and for food
trucks and night markets. The certificate comes from Trade Licences (I-22), which does not renew it while fees are owed.
"""
import datetime
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, page, paginate, today
from app.core.uch_calc import HALF_PAISA, ZERO, money, month_start, inr
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlMobileUnit, TrlVendor, TrlVendZone
from app.db.uch_models import UchLedger, UchUser
from app.schemas.uch import VendorDayIn
from .common import UchContext, audit, balances, day_text, get_setting, owed, owed_by, post, uch_context, user_ref, wards_of
from .users import find_user, user_dict

router = APIRouter()
KIND_TEXT = {"STATIONARY": "Fixed spot", "MOBILE": "Moves about", "TIME_SHARED": "Time-shared market", "FOOD_TRUCK": "Food truck", "ROUTE_TRUCK": "Food truck on a route", "GAS_CART": "Cart with cooking gas",
             "NIGHT_MARKET": "Night market"}


async def _records(db: AsyncSession, tenant_id: str, users: List[UchUser]) -> Dict[str, Dict[str, Any]]:
    """The certificate or licence behind each vendor's account, with its zone."""
    ids = [u.source_id for u in users if u.source == "VENDOR"]
    zones = {z.id: z for z in (await db.execute(select(TrlVendZone).where(TrlVendZone.tenant_id == tenant_id))).scalars().all()}
    out: Dict[str, Dict[str, Any]] = {}
    for table in (TrlVendor, TrlMobileUnit):
        for v in (await db.execute(select(table).where(table.tenant_id == tenant_id, table.id.in_(ids or [""])))).scalars().all():
            z = zones.get(v.zone_id)
            out[v.id] = {"kind": v.kind, "stalls": getattr(v, "stalls", None), "zone": z, "spotNo": getattr(v, "spot_no", None), "validTo": v.valid_to}
    return out


def fee_from(rules: Dict[str, Any], record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """{"amount", "working", "daily"} for one vendor from the city's vending fees."""
    if record is None:
        return {"amount": None, "working": None, "daily": False}
    kind, zone = record["kind"], record["zone"].kind if record["zone"] else "FREE"
    zone = zone if zone in ("FREE", "RESTRICTED") else "RESTRICTED"
    where = "restricted zone" if zone == "RESTRICTED" else "free zone"
    if kind in rules["daily"]:
        fee = money(rules["daily"][kind][zone])
        return {"amount": fee, "working": f"{inr(fee)} for each day at the market, {where}", "daily": True}
    upkeep = money(rules.get("upkeepMonthly") or 0)
    if kind in rules["monthly"]:
        base = money(rules["monthly"][kind][zone])
        return {"amount": base + upkeep, "working": f"{inr(base)} a month in a {where}, and {inr(upkeep)} for the zone's upkeep", "daily": False}
    if kind == "NIGHT_MARKET":
        each, stalls = money(rules["units"]["NIGHT_MARKET_STALL"]), int(record["stalls"] or 1)
        return {"amount": each * stalls, "working": f"{stalls} stalls at {inr(each)} a month", "daily": False}
    base = money(rules["units"].get(kind) or 0)
    return {"amount": base, "working": f"{inr(base)} a month", "daily": False}


async def vendor_fee(db: AsyncSession, tenant_id: str, u: UchUser) -> Dict[str, Any]:
    return fee_from(await get_setting(db, tenant_id, "vending"), (await _records(db, tenant_id, [u])).get(u.source_id))


async def vendor_fees(db: AsyncSession, tenant_id: str, users: List[UchUser]) -> Dict[str, Dict[str, Any]]:
    rules, records = await get_setting(db, tenant_id, "vending"), await _records(db, tenant_id, users)
    return {u.id: fee_from(rules, records.get(u.source_id)) for u in users if u.source == "VENDOR"}


async def renewal_block(db: AsyncSession, tenant_id: str, source_id: str) -> Optional[str]:
    """Why Trade Licences may not renew this vendor's certificate, or nothing."""
    u = await db.scalar(select(UchUser).where(UchUser.tenant_id == tenant_id, UchUser.source == "VENDOR", UchUser.source_id == source_id))
    if u is None:
        return None
    due = owed(await balances(db, tenant_id, "USER", u.user_no))
    if due > money((await get_setting(db, tenant_id, "vending")).get("blockRenewalOver") or 0):
        return f"{inr(due)} in vending fees is owed on account {u.user_no}. It is to be paid first."
    return None


@router.get("/vending")
async def list_vendors(search: Optional[str] = Query(None), how: Optional[str] = Query(None), zone: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """`how`: DAILY (to be collected today first), MONTHLY or OWING."""
    ctx.require("vending.view")
    base = select(UchUser).where(UchUser.tenant_id == ctx.tenant_id, UchUser.source == "VENDOR", UchUser.status == "ACTIVE", ctx.in_scope(UchUser.ward_id))
    if zone:
        base = base.where(UchUser.source_id.in_(select(TrlVendor.id).join(TrlVendZone, TrlVendZone.id == TrlVendor.zone_id).where(TrlVendZone.tenant_id == ctx.tenant_id, TrlVendZone.code == zone)))
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchUser.user_no, UchUser.name, UchUser.mobile, UchUser.source_no, UchUser.address)]))
    owing = UchUser.id.in_(select(UchLedger.user_id).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.ref_type == "USER", UchLedger.bucket != "DEPOSIT").group_by(UchLedger.user_id).having(func.sum(UchLedger.amount) > HALF_PAISA))
    tests = {"DAILY": UchUser.cycle == "DAILY", "MONTHLY": UchUser.cycle != "DAILY", "OWING": owing}
    counts = {k: await db.scalar(select(func.count()).select_from(base.where(t).subquery())) for k, t in tests.items()}
    rows, total = await paginate(db, (base.where(tests[how.upper()]) if how and how.upper() in tests else base).order_by(UchUser.address, UchUser.user_no), skip, limit)
    users = [u for u, in rows]
    paid = set((await db.execute(select(UchLedger.user_id).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.user_id.in_([u.id for u in users] or [""]), UchLedger.component == "VENDING_FEE",
                                                                UchLedger.txn_type == "DEMAND", UchLedger.entry_date == today()))).scalars().all())
    fees, records, wards, due = await vendor_fees(db, ctx.tenant_id, users), await _records(db, ctx.tenant_id, users), await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "USER", [u.user_no for u in users])
    items = []
    for u in users:
        r = records.get(u.source_id) or {}
        items.append({**user_dict(u, {}, wards, due.get(u.user_no, ZERO)), "vendorKind": r.get("kind"), "vendorKindText": KIND_TEXT.get(r.get("kind"), "Vendor"), "zoneName": r["zone"].name if r.get("zone") else None,
                      "spotNo": r.get("spotNo"), "validTo": r.get("validTo"), "fee": fees[u.id]["amount"], "feeWorking": fees[u.id]["working"], "daily": fees[u.id]["daily"], "paidToday": u.id in paid})
    return {**page(items, total, skip, limit), "counts": counts}


@router.post("/vending/today", status_code=201)
async def collect_today(p: VendorDayIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """The day's fee in a time-shared market: charged and received in one step, once a day."""
    from .money import receipt_dict, take_payment
    ctx.require("vending.collect")
    u = await find_user(db, ctx, p.user_no, lock=True)
    if u.source != "VENDOR" or u.status != "ACTIVE":
        raise bad_request("This is not a vendor's account.")
    fee = await vendor_fee(db, ctx.tenant_id, u)
    if not fee["daily"]:
        raise bad_request("This vendor is billed by the month. Collect it as a payment.")
    if p.mode == "UPI" and not (p.reference or "").strip():
        raise bad_request("Enter the payment's reference number.")
    day = today()
    if await db.scalar(select(UchLedger.id).where(UchLedger.tenant_id == ctx.tenant_id, UchLedger.user_id == u.id, UchLedger.component == "VENDING_FEE", UchLedger.txn_type == "DEMAND", UchLedger.entry_date == day).limit(1)):
        raise conflict("Today's fee is already collected from this vendor.")
    ref = user_ref(u)
    await post(db, ctx, ref, "DEMAND", "VENDING_FEE", "CURRENT", fee["amount"], narration=f"Market day {day_text(day)}")
    mode_key = f"DAY:{u.user_no}:{day}:{uuid.uuid4().hex[:8]}"
    receipt = await take_payment(db, ctx, ref, u, amount=fee["amount"], mode=p.mode, channel="FIELD", key=mode_key, instrument={"no": (p.reference or "").strip() or None})
    audit(db, ctx, "MARKET_DAY_PAID", "user", u.user_no, None, {"amount": fee["amount"], "receiptNo": receipt.receipt_no})
    await db.commit()
    return {**receipt_dict(receipt), "message": f"{inr(receipt.amount)} received from {u.name}. Receipt {receipt.receipt_no}."}


async def vending_sums(db: AsyncSession, tenant_id: str, day: datetime.date) -> Dict[str, Decimal]:
    """This month's vending fees charged and received."""
    out = {}
    for name, txn in (("charged", "DEMAND"), ("received", "PAYMENT")):
        total = await db.scalar(select(func.sum(UchLedger.amount)).where(UchLedger.tenant_id == tenant_id, UchLedger.component == "VENDING_FEE", UchLedger.txn_type == txn, UchLedger.entry_date >= month_start(day), UchLedger.entry_date <= day))
        out[name] = abs(money(total or 0))
    return out


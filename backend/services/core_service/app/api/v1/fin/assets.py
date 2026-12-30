"""
The Finance asset register (FIN-F16): asset classes, assets brought in from the opening balances or from spending already in
the books (capital work in progress is moved across by a voucher), improvements, revaluation, straight-line depreciation run
month by month, and disposal. An asset's value is the sum of its events whose vouchers are in the books, and the register is
checked against the ledger account by account.

The link to the Municipal Property register and the map (I-07, I-26) is a reference typed on the asset until Module 15 exists.
"""
import calendar
import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import monthly_depreciation
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today
from app.core.ptx_calc import financial_year_start, money
from app.db.fin_models import (
    FinAccountHead, FinAsset, FinAssetClass, FinAssetEvent, FinFund, FinFunction, FinVoucher, FinVoucherLine,
)
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import AssetClassIn, AssetIn, AssetSetupIn, DisposeIn, ImproveIn, MonthIn, RevalueIn
from .common import FinContext, audit, fin_context, next_number, set_setting
from .links import (
    ZERO, entry, fund_of, function_of, head_of, named, propose, setup_head, setup_view, state_of, vouchers_by_id, voucher_ref,
)
from .vouchers import POSTED_HOOKS, REVERSAL_GUARDS

router = APIRouter()
SETUP_KEYS = ("cwipHeadId", "reserveHeadId", "gainHeadId", "lossHeadId")


# ------------------------------------------------------------------------------------------------
# Setup and classes
# ------------------------------------------------------------------------------------------------

@router.get("/assets/setup")
async def asset_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("assets.view")
    return await setup_view(db, ctx, "assets.setup", SETUP_KEYS)


@router.put("/assets/setup")
async def save_asset_setup(payload: AssetSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("assets.setup")
    await head_of(db, ctx, payload.cwip_head_id, "the work-in-progress account", "ASSET")
    await head_of(db, ctx, payload.reserve_head_id, "the revaluation reserve account", "LIABILITY")
    await head_of(db, ctx, payload.gain_head_id, "the income account for profit on disposal", "INCOME")
    await head_of(db, ctx, payload.loss_head_id, "the expense account for losses", "EXPENSE")
    set_setting(db, ctx.tenant_id, "assets.setup", payload.model_dump(by_alias=True), ctx.username, "Asset accounts changed")
    audit(db, ctx, "ASSET_SETUP", "settings", None, None, payload.model_dump(by_alias=True))
    await db.commit()
    return await setup_view(db, ctx, "assets.setup", SETUP_KEYS)


def _class_dict(c: FinAssetClass, heads: Dict) -> Dict:
    def view(head_id):
        h = heads[head_id]
        return {"id": h.id, "code": h.code, "name": h.name}

    return {"id": c.id, "code": c.code, "name": c.name, "assetHead": view(c.asset_head_id), "accumulatedHead": view(c.accumulated_head_id),
            "expenseHead": view(c.expense_head_id), "lifeYears": c.life_years, "salvagePercent": float(c.salvage_percent), "isActive": c.is_active}


@router.get("/asset-classes")
async def list_classes(search: Optional[str] = Query(None), active_only: bool = Query(False, alias="activeOnly"), skip: int = Query(0, ge=0),
                       limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("assets.view")
    stmt = select(FinAssetClass).where(FinAssetClass.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAssetClass.code.ilike(like), FinAssetClass.name.ilike(like)))
    if active_only:
        stmt = stmt.where(FinAssetClass.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(FinAssetClass.code), skip, limit)
    classes = [c for (c,) in rows]
    heads = await named(db, FinAccountHead, [h for c in classes for h in (c.asset_head_id, c.accumulated_head_id, c.expense_head_id)])
    return page([_class_dict(c, heads) for c in classes], total, skip, limit)


async def save_class(db: AsyncSession, ctx: FinContext, p: AssetClassIn, row: Optional[FinAssetClass] = None) -> FinAssetClass:
    asset = await head_of(db, ctx, p.asset_head_id, "the asset account", "ASSET")
    accumulated = await head_of(db, ctx, p.accumulated_head_id, "the accumulated depreciation account", "ASSET")
    await head_of(db, ctx, p.expense_head_id, "the depreciation expense account", "EXPENSE")
    if asset.id == accumulated.id:
        raise bad_request("Accumulated depreciation is kept in its own account.")
    code = p.code.upper()
    stmt = select(FinAssetClass.id).where(FinAssetClass.tenant_id == ctx.tenant_id, FinAssetClass.code == code)
    if row:
        stmt = stmt.where(FinAssetClass.id != row.id)
    if await db.scalar(stmt):
        raise conflict(f"Asset class {code} already exists.")
    if row and row.asset_head_id != p.asset_head_id and await db.scalar(select(FinAsset.id).where(FinAsset.class_id == row.id).limit(1)):
        raise conflict("This class has assets, so its asset account cannot change.")
    if row is None:
        row = FinAssetClass(tenant_id=ctx.tenant_id)
        db.add(row)
    for key, value in p.model_dump().items():
        setattr(row, key, value)
    row.code = code
    await db.flush()
    audit(db, ctx, "ASSET_CLASS", "asset_class", row.id, None, {"code": code, "life": p.life_years})
    return row


@router.post("/asset-classes", status_code=201)
async def add_class(payload: AssetClassIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("assets.setup")
    row = await save_class(db, ctx, payload)
    await db.commit()
    return _class_dict(row, await named(db, FinAccountHead, [row.asset_head_id, row.accumulated_head_id, row.expense_head_id]))


@router.put("/asset-classes/{class_id}")
async def change_class(class_id: str, payload: AssetClassIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("assets.setup")
    row = await db.scalar(select(FinAssetClass).where(FinAssetClass.tenant_id == ctx.tenant_id, FinAssetClass.id == class_id))
    if row is None:
        raise not_found("This asset class was not found.")
    row = await save_class(db, ctx, payload, row)
    await db.commit()
    return _class_dict(row, await named(db, FinAccountHead, [row.asset_head_id, row.accumulated_head_id, row.expense_head_id]))


# ------------------------------------------------------------------------------------------------
# Where an asset stands
# ------------------------------------------------------------------------------------------------

async def _events(db: AsyncSession, tenant_id: str, asset_ids: Optional[List[str]] = None):
    stmt = select(FinAssetEvent).where(FinAssetEvent.tenant_id == tenant_id)
    if asset_ids is not None:
        stmt = stmt.where(FinAssetEvent.asset_id.in_(asset_ids or [""]))
    events = (await db.execute(stmt.order_by(FinAssetEvent.event_date, FinAssetEvent.created_at))).scalars().all()
    return events, await vouchers_by_id(db, [e.voucher_id for e in events])


def _standing(events, vouchers) -> Dict:
    """Cost and depreciation from the events that count, and what is still waiting."""
    counted = [e for e in events if state_of(vouchers.get(e.voucher_id)) == "posted"]
    waiting = [e for e in events if state_of(vouchers.get(e.voucher_id)) == "waiting"]
    cost = sum((e.cost_change for e in counted), ZERO)
    depreciation = sum((e.depreciation_change for e in counted), ZERO)
    disposed = any(e.kind == "DISPOSED" for e in counted)
    entered = any(e.kind == "ADDED" for e in counted)
    status = "DISPOSED" if disposed else "IN_USE" if entered else "WAITING" if any(e.kind == "ADDED" for e in waiting) else "REMOVED"
    run = max((e.run_month for e in counted if e.run_month), default=None)
    return {"cost": cost, "depreciation": depreciation, "value": cost - depreciation, "status": status, "waiting": bool(waiting),
            "depreciatedTo": run}


def _row(a: FinAsset, c: FinAssetClass, fund: FinFund, s: Dict) -> Dict:
    return {"id": a.id, "assetNo": a.asset_no, "name": a.name, "classId": c.id, "className": c.name, "fundCode": fund.code,
            "location": a.location, "externalRef": a.external_ref, "acquiredOn": a.acquired_on, "inUseFrom": a.in_use_from,
            "cost": float(s["cost"]), "depreciation": float(s["depreciation"]), "value": float(s["value"]), "status": s["status"],
            "waiting": s["waiting"], "depreciatedTo": s["depreciatedTo"]}


@router.get("/assets")
async def list_assets(search: Optional[str] = Query(None), class_id: Optional[str] = Query(None, alias="classId"), skip: int = Query(0, ge=0),
                      limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("assets.view")
    stmt = (select(FinAsset, FinAssetClass, FinFund).join(FinAssetClass, FinAssetClass.id == FinAsset.class_id)
            .join(FinFund, FinFund.id == FinAsset.fund_id).where(FinAsset.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAsset.asset_no.ilike(like), FinAsset.name.ilike(like), FinAsset.location.ilike(like), FinAsset.external_ref.ilike(like)))
    if class_id:
        stmt = stmt.where(FinAsset.class_id == class_id)
    rows, total = await paginate(db, stmt.order_by(FinAsset.asset_no), skip, limit)
    events, vouchers = await _events(db, ctx.tenant_id, [a.id for a, _, _ in rows])
    return page([_row(a, c, f, _standing([e for e in events if e.asset_id == a.id], vouchers)) for a, c, f in rows], total, skip, limit)


async def _asset(db: AsyncSession, ctx: FinContext, asset_id: str, lock: bool = False) -> FinAsset:
    stmt = select(FinAsset).where(FinAsset.tenant_id == ctx.tenant_id, FinAsset.id == asset_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This asset was not found.")
    return row


async def detail(db: AsyncSession, ctx: FinContext, asset: FinAsset) -> Dict:
    cls = await db.scalar(select(FinAssetClass).where(FinAssetClass.id == asset.class_id))
    fund = await db.scalar(select(FinFund).where(FinFund.id == asset.fund_id))
    function = await db.scalar(select(FinFunction).where(FinFunction.id == asset.function_id))
    events, vouchers = await _events(db, ctx.tenant_id, [asset.id])
    standing = _standing(events, vouchers)
    live = standing["status"] == "IN_USE" and not standing["waiting"] and ctx.can("assets.manage")
    return {**_row(asset, cls, fund, standing), "functionName": function.name, "lifeYears": cls.life_years,
            "events": [{"id": e.id, "kind": e.kind, "date": e.event_date, "cost": float(e.cost_change), "depreciation": float(e.depreciation_change),
                        "proceeds": float(e.proceeds), "remark": e.remark, "voucher": voucher_ref(vouchers.get(e.voucher_id)),
                        "state": state_of(vouchers.get(e.voucher_id))} for e in events],
            "can": {"improve": live, "revalue": live, "dispose": live}}


@router.get("/assets/{asset_id}")
async def get_asset(asset_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("assets.view")
    return await detail(db, ctx, await _asset(db, ctx, asset_id))


# ------------------------------------------------------------------------------------------------
# Spending already in the books that is not yet on the register
# ------------------------------------------------------------------------------------------------

async def _used_lines(db: AsyncSession, ctx: FinContext) -> List[str]:
    events, vouchers = await _events(db, ctx.tenant_id)
    return [e.source_line_id for e in events if e.source_line_id and state_of(vouchers.get(e.voucher_id)) != "gone"]


async def _spending(db: AsyncSession, ctx: FinContext, cls: FinAssetClass):
    """Unregistered debits on the class's asset account or on work in progress."""
    heads = [cls.asset_head_id]
    cwip = (await setup_view(db, ctx, "assets.setup", SETUP_KEYS)).get("cwipHeadId")
    if cwip:
        heads.append(cwip)
    ours = select(FinVoucher.id).where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.source_module == "ASSET")
    return (select(FinVoucherLine, FinVoucher, FinAccountHead).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
            .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.voucher_type.notin_(("OPENING", "CLOSING")),
                   FinVoucher.reversal_of_id.is_(None), FinVoucher.reversed_by_id.is_(None), FinVoucher.id.notin_(ours),
                   FinVoucherLine.account_head_id.in_(heads), FinVoucherLine.debit > 0,
                   FinVoucherLine.id.notin_((await _used_lines(db, ctx)) or [""])))


@router.get("/asset-spending")
async def asset_spending(class_id: str = Query(..., alias="classId"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                         limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("assets.view")
    cls = await db.scalar(select(FinAssetClass).where(FinAssetClass.tenant_id == ctx.tenant_id, FinAssetClass.id == class_id))
    if cls is None:
        raise bad_request("Choose an asset class.")
    stmt = await _spending(db, ctx, cls)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinVoucher.voucher_no.ilike(like), FinVoucher.narration.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinVoucher.voucher_date.desc(), FinVoucher.voucher_no), skip, limit)
    return page([{"id": x.id, "date": v.voucher_date, "voucherNo": v.voucher_no, "narration": v.narration, "accountName": h.name,
                  "fundId": v.fund_id, "amount": float(x.debit)} for x, v, h in rows], total, skip, limit)


async def _take(db: AsyncSession, ctx: FinContext, cls: FinAssetClass, fund_id: str, line_ids: List[str]):
    ids = list(dict.fromkeys(line_ids))
    found = (await db.execute((await _spending(db, ctx, cls)).where(FinVoucherLine.id.in_(ids or [""])))).all()
    if not ids or len(found) != len(ids):
        raise conflict("Choose spending that is not on the register yet. Refresh the list.")
    if any(v.fund_id != fund_id for _, v, _ in found):
        raise bad_request("The spending chosen belongs to another fund.")
    return found


async def _bring_in(db: AsyncSession, ctx: FinContext, asset: FinAsset, cls: FinAssetClass, kind: str, found, remark: Optional[str]):
    """Registers spending: what sits in the asset account is simply recorded; what sits in work in progress is moved across."""
    moving = [(x, v) for x, v, _ in found if x.account_head_id != cls.asset_head_id]
    voucher = None
    if moving:
        lines = []
        for x, _ in moving:
            lines += [entry(cls.asset_head_id, asset.function_id, debit=x.debit), entry(x.account_head_id, x.function_id, credit=x.debit)]
        voucher = await propose(db, ctx, source="ASSET", kind="JOURNAL", fund_id=asset.fund_id, when=today(), reference=asset.asset_no,
                                narration=f"{asset.asset_no} {asset.name}: work in progress capitalised", lines=lines)
    for x, v, _ in found:
        moved = x.account_head_id != cls.asset_head_id
        db.add(FinAssetEvent(tenant_id=ctx.tenant_id, asset_id=asset.id, kind=kind, event_date=today() if moved else v.voucher_date,
                             cost_change=x.debit, voucher_id=voucher.id if moved else None, source_line_id=x.id,
                             remark=remark or v.narration[:300], created_by=ctx.username))
    await db.flush()


async def add_asset(db: AsyncSession, ctx: FinContext, p: AssetIn) -> FinAsset:
    cls = await db.scalar(select(FinAssetClass).where(FinAssetClass.tenant_id == ctx.tenant_id, FinAssetClass.id == p.class_id,
                                                      FinAssetClass.is_active.is_(True)))
    if cls is None:
        raise bad_request("Choose an asset class that is in use.")
    await fund_of(db, ctx, p.fund_id)
    await function_of(db, ctx, p.function_id)
    if p.ward_id and not await db.scalar(select(Ward.id).where(Ward.tenant_id == ctx.tenant_id, Ward.id == p.ward_id)):
        raise bad_request("That ward was not found in this city.")
    if p.acquired_on > today() or p.in_use_from < p.acquired_on:
        raise bad_request("An asset is acquired by today and put to use on or after that day.")
    asset = FinAsset(tenant_id=ctx.tenant_id, asset_no=f"AST-{await next_number(db, ctx.tenant_id, 'asset'):06d}", created_by=ctx.username,
                     **p.model_dump(include={"name", "class_id", "fund_id", "function_id", "ward_id", "location", "external_ref",
                                             "acquired_on", "in_use_from"}))
    db.add(asset)
    await db.flush()
    if p.source == "OPENING":
        if not p.cost:
            raise bad_request("Give what the asset cost.")
        if p.accumulated > p.cost:
            raise bad_request("Depreciation so far cannot be more than the cost.")
        db.add(FinAssetEvent(tenant_id=ctx.tenant_id, asset_id=asset.id, kind="ADDED", event_date=p.acquired_on, cost_change=money(p.cost),
                             depreciation_change=money(p.accumulated), remark="Already in the opening balances", created_by=ctx.username))
        await db.flush()
    else:
        await _bring_in(db, ctx, asset, cls, "ADDED", await _take(db, ctx, cls, asset.fund_id, p.voucher_line_ids), None)
    audit(db, ctx, "ASSET_ADDED", "asset", asset.id, None, {"assetNo": asset.asset_no, "source": p.source})
    return asset


@router.post("/assets", status_code=201)
async def create_asset(payload: AssetIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("assets.manage")
    asset = await add_asset(db, ctx, payload)
    await db.commit()
    return await detail(db, ctx, asset)


async def _ready(db: AsyncSession, ctx: FinContext, asset_id: str):
    asset = await _asset(db, ctx, asset_id, lock=True)
    events, vouchers = await _events(db, ctx.tenant_id, [asset.id])
    standing = _standing(events, vouchers)
    if standing["status"] != "IN_USE":
        raise conflict("This asset is not in use.")
    if standing["waiting"]:
        raise conflict("A change to this asset is waiting for approval.")
    cls = await db.scalar(select(FinAssetClass).where(FinAssetClass.id == asset.class_id))
    return asset, cls, standing


@router.post("/assets/{asset_id}/improve")
async def improve(asset_id: str, payload: ImproveIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("assets.manage")
    asset, cls, _ = await _ready(db, ctx, asset_id)
    await _bring_in(db, ctx, asset, cls, "IMPROVED", await _take(db, ctx, cls, asset.fund_id, payload.voucher_line_ids), payload.remark)
    audit(db, ctx, "ASSET_IMPROVED", "asset", asset.id, None, {"remark": payload.remark})
    await db.commit()
    return await detail(db, ctx, asset)


@router.post("/assets/{asset_id}/revalue")
async def revalue(asset_id: str, payload: RevalueIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Sets a new written-down value: a rise goes to the revaluation reserve, a fall is a loss."""
    ctx.require("assets.manage")
    asset, cls, standing = await _ready(db, ctx, asset_id)
    change = money(payload.new_value) - standing["value"]
    if change == 0:
        raise bad_request("That is the value it already stands at.")
    other = await setup_head(db, ctx, "assets.setup", "reserveHeadId" if change > 0 else "lossHeadId",
                             "the revaluation reserve and loss accounts", "Fixed assets, Setup")
    voucher = await propose(db, ctx, source="ASSET", kind="JOURNAL", fund_id=asset.fund_id, when=today(), reference=asset.asset_no,
                            narration=f"{asset.asset_no} {asset.name} revalued: {payload.reason}",
                            lines=[entry(cls.asset_head_id, asset.function_id, debit=change), entry(other, asset.function_id, credit=change)])
    db.add(FinAssetEvent(tenant_id=ctx.tenant_id, asset_id=asset.id, kind="REVALUED", event_date=today(), cost_change=change,
                         voucher_id=voucher.id, remark=payload.reason, created_by=ctx.username))
    audit(db, ctx, "ASSET_REVALUED", "asset", asset.id, None, {"change": float(change)})
    await db.commit()
    return await detail(db, ctx, asset)


@router.post("/assets/{asset_id}/dispose")
async def dispose(asset_id: str, payload: DisposeIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("assets.manage")
    asset, _ = await dispose_asset(db, ctx, asset_id, payload)
    await db.commit()
    return await detail(db, ctx, asset)


async def dispose_asset(db: AsyncSession, ctx: FinContext, asset_id: str, payload: DisposeIn) -> Tuple[FinAsset, FinVoucher]:
    """Takes the asset off the register once its voucher is approved. Also used by Stores when a disposal is done (INV-FR-015). The caller commits."""
    asset, cls, standing = await _ready(db, ctx, asset_id)
    if payload.disposal_date < asset.in_use_from or payload.disposal_date > today():
        raise bad_request("A disposal is dated while the asset was held, up to today.")
    proceeds = money(payload.proceeds)
    lines = [entry(cls.accumulated_head_id, asset.function_id, debit=standing["depreciation"]),
             entry(cls.asset_head_id, asset.function_id, credit=standing["cost"])]
    if proceeds:
        money_head = await head_of(db, ctx, payload.money_head_id, "the cash or bank account that received the money", "ASSET")
        if money_head.kind not in ("CASH", "BANK", "CHEQUES"):
            raise bad_request("Choose a cash or bank account.")
        lines.append(entry(money_head.id, asset.function_id, debit=proceeds))
    gain = proceeds - standing["value"]
    if gain:
        other = await setup_head(db, ctx, "assets.setup", "gainHeadId" if gain > 0 else "lossHeadId", "the gain and loss accounts", "Fixed assets, Setup")
        lines.append(entry(other, asset.function_id, credit=gain))
    voucher = await propose(db, ctx, source="ASSET", kind="RECEIPT" if proceeds else "JOURNAL", fund_id=asset.fund_id,
                            when=payload.disposal_date, reference=asset.asset_no,
                            narration=f"{asset.asset_no} {asset.name} disposed of: {payload.reason}", lines=lines)
    db.add(FinAssetEvent(tenant_id=ctx.tenant_id, asset_id=asset.id, kind="DISPOSED", event_date=payload.disposal_date,
                         cost_change=-standing["cost"], depreciation_change=-standing["depreciation"], proceeds=proceeds,
                         voucher_id=voucher.id, remark=payload.reason, created_by=ctx.username))
    audit(db, ctx, "ASSET_DISPOSED", "asset", asset.id, None, {"proceeds": float(proceeds)})
    return asset, voucher


# ------------------------------------------------------------------------------------------------
# Depreciation
# ------------------------------------------------------------------------------------------------

def _month_end(month: str) -> datetime.date:
    year, number = (int(x) for x in month.split("-"))
    return datetime.date(year, number, calendar.monthrange(year, number)[1])


def _months_between(first: str, last: str) -> int:
    fy, fm = (int(x) for x in first.split("-"))
    ly, lm = (int(x) for x in last.split("-"))
    return (ly - fy) * 12 + lm - fm + 1


def _after(month: str) -> str:
    return (_month_end(month) + datetime.timedelta(days=1)).strftime("%Y-%m")


async def _runs(db: AsyncSession, ctx: FinContext):
    events = (await db.execute(select(FinAssetEvent).where(FinAssetEvent.tenant_id == ctx.tenant_id, FinAssetEvent.kind == "DEPRECIATED"))).scalars().all()
    vouchers = await vouchers_by_id(db, [e.voucher_id for e in events])
    runs: Dict[str, Dict] = {}
    for e in events:
        state = state_of(vouchers.get(e.voucher_id))
        if state == "gone":
            continue
        run = runs.setdefault(e.run_month, {"month": e.run_month, "amount": ZERO, "assets": 0, "waiting": False, "vouchers": {}})
        run["amount"] += e.depreciation_change
        run["assets"] += 1
        run["waiting"] = run["waiting"] or state == "waiting"
        run["vouchers"][e.voucher_id] = voucher_ref(vouchers.get(e.voucher_id))
    return [runs[m] for m in sorted(runs, reverse=True)]


@router.get("/depreciation")
async def list_runs(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                    ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("assets.view")
    runs = [r for r in await _runs(db, ctx) if not (search and search.strip()) or search.strip() in r["month"]]
    items = [{**r, "amount": float(r["amount"]), "vouchers": list(r["vouchers"].values())} for r in runs[skip:skip + limit]]
    return page(items, len(runs), skip, limit)


async def work_out_depreciation(db: AsyncSession, ctx: FinContext, month: str) -> List[Dict]:
    """What each asset loses from the month after the last run (or the start of the year) up to `month`."""
    end = _month_end(month)
    if end >= today():
        raise bad_request("Depreciation is run for a month that has ended.")
    runs = await _runs(db, ctx)
    if any(r["waiting"] for r in runs):
        raise conflict("A depreciation run is waiting for approval.")
    last = runs[0]["month"] if runs else None
    first = _after(last) if last else financial_year_start(end).strftime("%Y-%m")
    if month < first:
        raise conflict(f"Depreciation is already run up to {_month_end(last).strftime('%B %Y')}.")
    rows = (await db.execute(select(FinAsset, FinAssetClass).join(FinAssetClass, FinAssetClass.id == FinAsset.class_id)
                             .where(FinAsset.tenant_id == ctx.tenant_id, FinAssetClass.life_years > 0).order_by(FinAsset.asset_no))).all()
    events, vouchers = await _events(db, ctx.tenant_id, [a.id for a, _ in rows])
    out = []
    for asset, cls in rows:
        mine = [e for e in events if e.asset_id == asset.id]
        standing = _standing(mine, vouchers)
        if standing["status"] == "DISPOSED" or standing["status"] == "REMOVED":
            continue
        if standing["waiting"]:
            raise conflict(f"A change to {asset.asset_no} is waiting for approval. Settle it before running depreciation.")
        months = _months_between(max(first, asset.in_use_from.strftime("%Y-%m")), month)
        if months <= 0:
            continue
        amount = monthly_depreciation(standing["cost"], cls.salvage_percent, cls.life_years, standing["depreciation"], months)
        if amount > 0:
            out.append({"asset": asset, "cls": cls, "months": months, "amount": amount})
    return out


@router.get("/depreciation/preview")
async def preview_depreciation(month: str = Query(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"), ctx: FinContext = Depends(fin_context),
                               db: AsyncSession = Depends(get_read_db)):
    ctx.require("assets.view")
    rows = await work_out_depreciation(db, ctx, month)
    return {"month": month, "assets": len(rows), "amount": float(sum((r["amount"] for r in rows), ZERO))}


async def run_depreciation(db: AsyncSession, ctx: FinContext, month: str) -> List[FinVoucher]:
    rows = await work_out_depreciation(db, ctx, month)
    if not rows:
        raise bad_request("No asset has anything to depreciate up to that month.")
    made = []
    end = _month_end(month)
    for fund_id in sorted({r["asset"].fund_id for r in rows}):
        mine = [r for r in rows if r["asset"].fund_id == fund_id]
        grouped: Dict = {}
        for r in mine:
            for head, sign in ((r["cls"].expense_head_id, 1), (r["cls"].accumulated_head_id, -1)):
                key = (head, r["asset"].function_id)
                grouped[key] = grouped.get(key, ZERO) + sign * r["amount"]
        voucher = await propose(db, ctx, source="ASSET", kind="JOURNAL", fund_id=fund_id, when=end, reference=month,
                                narration=f"Depreciation up to {end.strftime('%B %Y')} on {len(mine)} assets",
                                lines=[entry(h, f, debit=v) for (h, f), v in grouped.items()])
        for r in mine:
            db.add(FinAssetEvent(tenant_id=ctx.tenant_id, asset_id=r["asset"].id, kind="DEPRECIATED", event_date=end,
                                 depreciation_change=r["amount"], voucher_id=voucher.id, run_month=month,
                                 remark=f"{r['months']} month{'' if r['months'] == 1 else 's'}", created_by=ctx.username))
        made.append(voucher)
    audit(db, ctx, "DEPRECIATION_RUN", "depreciation", None, None, {"month": month, "assets": len(rows)})
    await db.flush()
    return made


@router.post("/depreciation", status_code=201)
async def create_run(payload: MonthIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("assets.manage")
    made = await run_depreciation(db, ctx, payload.month)
    await db.commit()
    return {"month": payload.month, "numbers": [v.draft_no for v in made]}


# ------------------------------------------------------------------------------------------------
# The register against the ledger
# ------------------------------------------------------------------------------------------------

@router.get("/assets-control")
async def control(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Asset account by asset account: what the books hold against what the register holds (a short fixed list)."""
    ctx.require("assets.view")
    rows = (await db.execute(select(FinAsset, FinAssetClass).join(FinAssetClass, FinAssetClass.id == FinAsset.class_id)
                             .where(FinAsset.tenant_id == ctx.tenant_id))).all()
    events, vouchers = await _events(db, ctx.tenant_id)
    register: Dict[str, Decimal] = {}
    classes = (await db.execute(select(FinAssetClass).where(FinAssetClass.tenant_id == ctx.tenant_id))).scalars().all()
    for c in classes:
        register.setdefault(c.asset_head_id, ZERO)
        register.setdefault(c.accumulated_head_id, ZERO)
    for asset, cls in rows:
        standing = _standing([e for e in events if e.asset_id == asset.id], vouchers)
        register[cls.asset_head_id] += standing["cost"]
        register[cls.accumulated_head_id] -= standing["depreciation"]
    nets = dict((await db.execute(
        select(FinVoucherLine.account_head_id, func.sum(FinVoucherLine.debit - FinVoucherLine.credit))
        .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucherLine.account_head_id.in_(list(register) or [""]))
        .group_by(FinVoucherLine.account_head_id))).all())
    heads = await named(db, FinAccountHead, list(register))
    out = [{"code": heads[h].code, "name": heads[h].name, "books": float(money(nets.get(h) or 0)), "register": float(register[h]),
            "difference": float(money(nets.get(h) or 0) - register[h])} for h in register]
    return {"rows": sorted(out, key=lambda x: x["code"]), "agrees": all(x["difference"] == 0 for x in out)}


async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    mine = (await db.execute(select(FinAssetEvent).where(FinAssetEvent.tenant_id == ctx.tenant_id, FinAssetEvent.voucher_id == voucher.id))).scalars().all()
    registered = await db.scalar(select(FinAssetEvent.id).where(
        FinAssetEvent.tenant_id == ctx.tenant_id,
        FinAssetEvent.source_line_id.in_(select(FinVoucherLine.id).where(FinVoucherLine.voucher_id == voucher.id)),
        FinAssetEvent.voucher_id.is_(None)).limit(1))
    if registered:
        return "Spending in this voucher is on the asset register, so it stays. Dispose of the asset or revalue it instead."
    if not mine:
        return None
    if mine[0].kind == "DEPRECIATED":
        runs = await _runs(db, ctx)
        if runs and mine[0].run_month < runs[0]["month"]:
            return "A later depreciation run rests on this one. Reverse that first."
        return None
    events, vouchers = await _events(db, ctx.tenant_id, [e.asset_id for e in mine])
    later = [e for e in events if e.voucher_id != voucher.id and e.created_at > max(x.created_at for x in mine)
             and state_of(vouchers.get(e.voucher_id)) != "gone"]
    return "Later changes to this asset rest on this voucher. Undo those first." if later else None


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    if voucher.reversal_of_id:
        original = await db.scalar(select(FinVoucher).where(FinVoucher.id == voucher.reversal_of_id))
        if original is not None and original.source_module != "ASSET":
            reason = await _reversal_guard(db, ctx, original)
            if reason:
                raise conflict(reason)


REVERSAL_GUARDS.append(_reversal_guard)
POSTED_HOOKS.append(_on_posted)

"""Suppliers are Finance's payees, seen from the stores: who may be ordered from, how they have delivered, and the prices agreed with them (SRS INV-FR-005, 006)."""
import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import with_gst
from app.core.module_kit import bad_request, conflict, counted, day_text, not_found, page, paginate, today
from app.db.fin_models import FinVendor
from app.db.inv_buy_models import InvOrder, InvRateContract, InvReceipt, InvReceiptLine
from app.db.inv_models import InvItem
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import ContractIn, ReasonIn

from .common import InvContext, audit, inv_context, items_of, load_item, note

router = APIRouter()


async def vendors_of(db: AsyncSession, tenant_id: str, ids: Iterable[Optional[str]]) -> Dict[str, FinVendor]:
    ids = {i for i in ids if i}
    return {v.id: v for v in (await db.execute(select(FinVendor).where(FinVendor.tenant_id == tenant_id, FinVendor.id.in_(ids or {""})))).scalars().all()}


async def need_vendor(db: AsyncSession, ctx: InvContext, vendor_id: Optional[str], *, ordering: bool = False) -> FinVendor:
    """A blocked firm takes no part; an order goes only to one Finance has verified."""
    v = (await vendors_of(db, ctx.tenant_id, [vendor_id])).get(vendor_id or "")
    if v is None:
        raise bad_request("Choose the supplier from Finance’s list of payees.")
    if v.status == "BLOCKED":
        raise bad_request(f"{v.name} is blocked in Finance{f': {v.status_reason}' if v.status_reason else ''}.")
    if ordering and v.status != "ACTIVE":
        raise bad_request(f"Finance has not verified {v.name} yet. An order can go to them once it has.")
    return v


async def record_of(db: AsyncSession, tenant_id: str, ids: Sequence[str]) -> Dict[str, Dict[str, int]]:
    """How each supplier has delivered: orders, deliveries, late ones, and those with goods refused."""
    O, R, X = InvOrder, InvReceipt, InvReceiptLine
    out: Dict[str, Dict[str, int]] = {i: {"orders": 0, "deliveries": 0, "late": 0, "refused": 0} for i in ids}
    for v, n in (await db.execute(select(O.vendor_id, func.count(O.id)).where(O.tenant_id == tenant_id, O.vendor_id.in_(list(ids) or [""]), O.state != "CANCELLED").group_by(O.vendor_id))).all():
        out[v]["orders"] = n
    bad = select(X.receipt_id).where(X.tenant_id == tenant_id, X.rejected > 0)
    for v, late, rejected in (await db.execute(select(O.vendor_id, R.late_days, R.id.in_(bad)).join(R, R.order_id == O.id)
                                               .where(O.tenant_id == tenant_id, O.vendor_id.in_(list(ids) or [""]), R.state == "INSPECTED"))).all():
        out[v]["deliveries"] += 1
        out[v]["late"] += late > 0
        out[v]["refused"] += bool(rejected)
    return out


@router.get("/suppliers")
async def list_suppliers(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view")
    V = FinVendor
    stmt = select(V).where(V.tenant_id == ctx.tenant_id, V.kind.in_(("SUPPLIER", "CONTRACTOR", "OTHER")), V.status != "BLOCKED")
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(V.name.ilike(like), V.vendor_no.ilike(like), V.gstin.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(V.kind != "SUPPLIER", V.name), skip, limit)
    record = await record_of(db, ctx.tenant_id, [v.id for (v,) in rows])
    return page([{"id": v.id, "number": v.vendor_no, "name": v.name, "gstin": v.gstin, "mobile": v.mobile, "verified": v.status == "ACTIVE", "record": record[v.id]} for (v,) in rows], total, skip, limit)


# ---- rate contracts -----------------------------------------------------------------------------------------------------

def in_force(day: Optional[datetime.date] = None):
    C, day = InvRateContract, day or today()
    return (C.valid_from <= day) & (C.valid_to >= day) & C.ended_on.is_(None)


async def contracts_for(db: AsyncSession, tenant_id: str, item_ids: Sequence[str]) -> Dict[str, List[Tuple[InvRateContract, FinVendor]]]:
    """item -> the prices agreed for it today, the lowest first. A firm blocked since is left out."""
    C, V = InvRateContract, FinVendor
    out: Dict[str, List[Tuple[InvRateContract, FinVendor]]] = {}
    for c, v in (await db.execute(select(C, V).join(V, V.id == C.vendor_id).where(C.tenant_id == tenant_id, C.item_id.in_(list(item_ids) or [""]), in_force(), V.status == "ACTIVE"))).all():
        out.setdefault(c.item_id, []).append((c, v))
    for rows in out.values():
        rows.sort(key=lambda r: with_gst(r[0].rate, r[0].gst_percent, 1))
    return out


async def one_contractor(db: AsyncSession, tenant_id: str, wanted: Dict[str, Any]) -> Optional[Tuple[FinVendor, Dict[str, InvRateContract]]]:
    """The supplier whose contracts cover every item (item id -> quantity), the cheapest if several do."""
    found = await contracts_for(db, tenant_id, list(wanted))
    if not wanted or set(found) != set(wanted):
        return None
    best: Dict[str, Tuple[FinVendor, Dict[str, InvRateContract]]] = {}
    for item_id, rows in found.items():
        for c, v in rows:
            best.setdefault(v.id, (v, {}))[1].setdefault(item_id, c)
    whole = [x for x in best.values() if len(x[1]) == len(wanted)]
    return min(whole, key=lambda x: sum(with_gst(c.rate, c.gst_percent, wanted[i]) for i, c in x[1].items()), default=None)


def contract_dict(c: InvRateContract, item: InvItem, v: Optional[FinVendor]) -> Dict[str, Any]:
    left = (c.valid_to - today()).days
    state = "ENDED" if c.ended_on or left < 0 else "COMING" if c.valid_from > today() else "ENDING" if left <= 30 else "ON"
    return {"id": c.id, "contractNo": c.contract_no, "vendorId": c.vendor_id, "vendorName": v.name if v else "", "itemCode": item.code, "itemName": item.name, "unit": item.unit, "rate": c.rate, "gstPercent": c.gst_percent,
            "withTax": with_gst(c.rate, c.gst_percent, 1), "deliveryDays": c.delivery_days, "validFrom": c.valid_from, "validTo": c.valid_to, "daysLeft": left, "endedOn": c.ended_on, "endReason": c.end_reason, "state": state}


@router.get("/contracts")
async def list_contracts(search: Optional[str] = Query(None), view: str = Query("now"), item: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                         ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view")
    C, I, V = InvRateContract, InvItem, FinVendor
    stmt = select(C, I, V).join(I, I.id == C.item_id).join(V, V.id == C.vendor_id).where(C.tenant_id == ctx.tenant_id)
    live = C.ended_on.is_(None) & (C.valid_to >= today())
    if view in ("now", "ended"):
        stmt = stmt.where(live if view == "now" else ~live)
    if item:
        stmt = stmt.where(I.code == item.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.contract_no.ilike(like), I.code.ilike(like), I.name.ilike(like), V.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(C.valid_to, C.contract_no, I.name), skip, limit)
    return page([contract_dict(*r) for r in rows], total, skip, limit)


async def add_contract(db: AsyncSession, ctx: InvContext, p: ContractIn) -> int:
    v = await need_vendor(db, ctx, p.vendor_id, ordering=True)
    if p.valid_to < today():
        raise bad_request("This contract is over already.")
    seen = set()
    for x in p.lines:
        item = await load_item(db, ctx, x.item)
        if item.id in seen:
            raise bad_request(f"{item.name} is there twice.")
        seen.add(item.id)
        C = InvRateContract
        if await db.scalar(select(C.id).where(C.tenant_id == ctx.tenant_id, C.vendor_id == v.id, C.item_id == item.id, C.ended_on.is_(None), C.valid_from <= p.valid_to, C.valid_to >= p.valid_from)):
            raise conflict(f"{v.name} already has a contract for {item.name} in these days. End it first.")
        db.add(C(tenant_id=ctx.tenant_id, contract_no=p.contract_no, vendor_id=v.id, item_id=item.id, rate=x.rate, gst_percent=x.gst_percent, delivery_days=p.delivery_days, valid_from=p.valid_from, valid_to=p.valid_to,
                 created_by=ctx.username))
        note(db, ctx, "ITEM", item.code, f"On rate contract {p.contract_no} with {v.name} until {day_text(p.valid_to)}")
    audit(db, ctx, "CONTRACT_ADDED", "contract", p.contract_no, None, {"vendor": v.name, "items": len(p.lines), "until": p.valid_to})
    await db.flush()
    return len(p.lines)


@router.post("/contracts", status_code=201)
async def add(p: ContractIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    n = await add_contract(db, ctx, p)
    await db.commit()
    return {"message": f"Contract {p.contract_no} is kept for {counted(n, 'item')}. An order for them can be placed at once."}


@router.post("/contracts/{contract_id}/end")
async def end(contract_id: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    c = await db.scalar(select(InvRateContract).where(InvRateContract.tenant_id == ctx.tenant_id, InvRateContract.id == contract_id).with_for_update())
    if c is None:
        raise not_found("This contract was not found.")
    if c.ended_on or c.valid_to < today():
        raise conflict("This contract has ended already.")
    c.ended_on, c.end_reason = today(), p.reason
    item = (await items_of(db, ctx.tenant_id, [c.item_id]))[c.item_id]
    audit(db, ctx, "CONTRACT_ENDED", "contract", c.contract_no, None, {"item": item.name, "reason": p.reason})
    note(db, ctx, "ITEM", item.code, f"Rate contract {c.contract_no} ended: {p.reason}")
    await db.commit()
    return {"message": f"{item.name} is no longer on contract {c.contract_no}."}

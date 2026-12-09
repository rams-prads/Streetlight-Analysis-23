"""
Municipal bonds (FIN-F29): the proposal and its Council and State approvals, the issue and its schedule, the spending paid
from the money raised, the escrow that takes pledged revenue and tops up the interest account, the sinking fund and the debt
service reserve before releasing the rest, interest and redemption through payment orders, the covenant and disclosure
calendar, and the Ministry's incentive. No connection to an exchange, depository or trustee is built (E-28): schedules and
reports download as files.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import accrued_share, add_months, bond_schedule, waterfall
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinBankAccount, FinBond, FinBondApproval, FinBondDue, FinBondIncentive, FinBondUse, FinCovenant, FinEscrowRun,
    FinFund, FinPaymentItem, FinVoucher, FinVoucherLine,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import (
    BondApprovalIn, BondIn, BondIssueIn, BondUseIn, CovenantDoneIn, CovenantIn, DateIn, IncentiveIn, IncentiveReceiptIn, ReasonBody,
)
from .common import FinContext, audit, csv_response, fin_context, get_setting, next_number
from .links import ZERO, bank_of, entry, function_of, head_of, named, propose, state_of, vouchers_by_id, voucher_ref
from .masters import spendable_heads
from .payments import STILL_PAYABLE, WAITING, _like, _taken
from .sources import MODULES
from .vouchers import REVERSAL_GUARDS

router = APIRouter()
DUE_AHEAD = datetime.timedelta(days=30)
YEAR = datetime.timedelta(days=365)
BANKS = ("proceeds", "escrow", "interest", "reserve", "sinking", "operating")
APPROVALS = {"COUNCIL": "Council resolution", "STATE": "State government approval", "OTHER": "Other approval"}


async def _bond(db: AsyncSession, ctx: FinContext, bond_id: str, lock: bool = False) -> FinBond:
    stmt = select(FinBond).where(FinBond.tenant_id == ctx.tenant_id, FinBond.id == bond_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This bond was not found.")
    return row


async def _parts(db: AsyncSession, tenant_id: str, bonds: List[FinBond]):
    ids = [b.id for b in bonds] or [""]
    dues = (await db.execute(select(FinBondDue).where(FinBondDue.bond_id.in_(ids)).order_by(FinBondDue.number))).scalars().all()
    items = (await db.execute(select(FinPaymentItem).where(
        FinPaymentItem.tenant_id == tenant_id, FinPaymentItem.kind.in_(("BONDPRIN", "BONDINT")),
        FinPaymentItem.ref_id.in_([d.id for d in dues] or [""])))).scalars().all()
    return dues, items, await vouchers_by_id(db, [b.voucher_id for b in bonds])


def _issued(bond: FinBond, vouchers) -> Optional[str]:
    """posted, waiting or gone once issued; None while it is only proposed (or its issue voucher was thrown away)."""
    if bond.status != "ISSUED":
        return None
    state = state_of(vouchers.get(bond.voucher_id))
    return None if state == "gone" else state


def _figures(bond: FinBond, dues, items, vouchers) -> Dict:
    mine = [d for d in dues if d.bond_id == bond.id]
    paid = {(i.ref_id, i.kind) for i in items if i.status == "PAID"}
    state = _issued(bond, vouchers)
    redeemed = sum((d.principal for d in mine if (d.id, "BONDPRIN") in paid), ZERO)
    interest = sum((d.interest for d in mine if (d.id, "BONDINT") in paid), ZERO)
    waiting = [d for d in mine if (d.principal > 0 and (d.id, "BONDPRIN") not in paid) or (d.interest > 0 and (d.id, "BONDINT") not in paid)]
    posted = state == "posted"
    return {"state": state, "redeemed": redeemed, "interestPaid": interest, "outstanding": bond.amount - redeemed if posted else ZERO,
            "nextDue": waiting[0].due_on if posted and waiting else None,
            "overdue": sum(1 for d in waiting if d.due_on < today()) if posted else 0, "dues": mine, "paid": paid}


def _status(bond: FinBond, f: Dict) -> str:
    if bond.status == "DROPPED":
        return "DROPPED"
    if f["state"] is None:
        return "PROPOSED"
    if f["state"] == "waiting":
        return "WAITING"
    return "REDEEMED" if not f["outstanding"] else "OUTSTANDING"


def _row(bond: FinBond, f: Dict) -> Dict:
    return {"id": bond.id, "bondNo": bond.bond_no, "name": bond.name, "green": bond.green, "amount": float(bond.amount),
            "couponRate": float(bond.coupon_rate), "tenorYears": bond.tenor_years, "issueDate": bond.issue_date if f["state"] else None,
            "trustee": bond.trustee, "status": _status(bond, f), "outstanding": float(f["outstanding"]), "nextDue": f["nextDue"],
            "overdue": f["overdue"]}


async def outstanding_bonds(db: AsyncSession, tenant_id: str) -> List[Dict]:
    """Bonds whose issue is in the books, with their dues and what is paid."""
    rows = (await db.execute(select(FinBond).where(FinBond.tenant_id == tenant_id, FinBond.status == "ISSUED")
                             .order_by(FinBond.bond_no))).scalars().all()
    dues, items, vouchers = await _parts(db, tenant_id, rows)
    out = []
    for bond in rows:
        f = _figures(bond, dues, items, vouchers)
        if f["state"] == "posted":
            out.append({"bond": bond, **f})
    return out


async def debt(db: AsyncSession, tenant_id: str, as_of: datetime.date) -> Dict:
    outstanding, service = ZERO, ZERO
    for x in await outstanding_bonds(db, tenant_id):
        outstanding += x["outstanding"]
        for d in x["dues"]:
            if d.due_on <= as_of + YEAR:
                service += (ZERO if (d.id, "BONDPRIN") in x["paid"] else d.principal) + (ZERO if (d.id, "BONDINT") in x["paid"] else d.interest)
    return {"outstanding": outstanding, "service": service}


async def collected(db: AsyncSession, tenant_id: str, bond: FinBond, start: datetime.date, end: datetime.date) -> Decimal:
    """What the pledged modules took in between two dates, from their own subledgers."""
    total = ZERO
    for code in bond.pledged_modules.split(","):
        L = MODULES[code].ledger
        value = await db.scalar(select(func.coalesce(func.sum(L.amount), 0)).where(
            L.tenant_id == tenant_id, L.txn_type == "PAYMENT", L.entry_date >= start, L.entry_date <= end))
        total -= money(value or 0)
    return max(total, ZERO)


async def _balance(db: AsyncSession, tenant_id: str, head_id: str, upto: datetime.date) -> Decimal:
    value = await db.scalar(select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0))
                            .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                            .where(FinVoucherLine.tenant_id == tenant_id, FinVoucher.status == "POSTED",
                                   FinVoucherLine.account_head_id == head_id, FinVoucher.voucher_date <= upto))
    return money(value or 0)


async def _banks(db: AsyncSession, bond: FinBond) -> Dict[str, FinBankAccount]:
    found = await named(db, FinBankAccount, [getattr(bond, f"{k}_bank_id") for k in BANKS])
    return {k: found[getattr(bond, f"{k}_bank_id")] for k in BANKS}


async def _uses(db: AsyncSession, tenant_id: str, bond_id: Optional[str] = None):
    """Uses whose spending still stands in the books."""
    stmt = (select(FinBondUse, FinVoucherLine, FinVoucher, FinAccountHead)
            .join(FinVoucherLine, FinVoucherLine.id == FinBondUse.voucher_line_id)
            .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
            .where(FinBondUse.tenant_id == tenant_id, FinVoucher.status == "POSTED", FinVoucher.reversed_by_id.is_(None)))
    if bond_id:
        stmt = stmt.where(FinBondUse.bond_id == bond_id)
    return (await db.execute(stmt.order_by(FinVoucher.voucher_date))).all()


async def _runs(db: AsyncSession, bond_id: str):
    rows = (await db.execute(select(FinEscrowRun).where(FinEscrowRun.bond_id == bond_id).order_by(FinEscrowRun.run_date))).scalars().all()
    return rows, await vouchers_by_id(db, [r.voucher_id for r in rows])


async def escrow_figures(db: AsyncSession, ctx: FinContext, bond: FinBond, on: datetime.date) -> Dict:
    """What a pass of the escrow on a date would move, without moving it."""
    dues, items, vouchers = await _parts(db, ctx.tenant_id, [bond])
    f = _figures(bond, dues, items, vouchers)
    if f["state"] != "posted":
        raise conflict("The bond is not yet issued in the books.")
    runs, seen = await _runs(db, bond.id)
    live = [r for r in runs if state_of(seen.get(r.voucher_id)) != "gone"]
    last = live[-1] if live else None
    if last and state_of(seen.get(last.voucher_id)) == "waiting":
        raise conflict("Approve the voucher of the earlier escrow pass first.")
    if on > today() or on < bond.issue_date or (last and on <= last.run_date):
        raise bad_request("A pass is dated after the one before it, from the issue up to today.")
    start = last.run_date + datetime.timedelta(days=1) if last else bond.issue_date
    banks = await _banks(db, bond)
    balances = {k: await _balance(db, ctx.tenant_id, banks[k].account_head_id, on) for k in ("escrow", "interest", "sinking", "reserve", "operating")}
    taken = await collected(db, ctx.tenant_id, bond, start, on)
    routed = min(taken, max(balances["operating"], ZERO)) if bond.route_collections else ZERO

    def target(part: str, kind: str) -> Decimal:
        """Anything overdue in full, and the next payment built up evenly since the one before."""
        mine = [d for d in f["dues"] if getattr(d, part) > 0]
        owed = sum((getattr(d, part) for d in mine if d.due_on <= on and (d.id, kind) not in f["paid"]), ZERO)
        later = [d for d in mine if d.due_on > on and (d.id, kind) not in f["paid"]]
        if later:
            before = max([d.due_on for d in mine if d.due_on < later[0].due_on], default=bond.issue_date)
            owed += accrued_share(getattr(later[0], part), before, later[0].due_on, on)
        return owed

    targets = {"interest": target("interest", "BONDINT"), "sinking": target("principal", "BONDPRIN"), "reserve": bond.reserve_required}
    result = waterfall(max(balances["escrow"], ZERO) + routed,
                       [(k, targets[k] - balances[k]) for k in ("interest", "sinking", "reserve")])
    return {"on": on, "from": start, "collected": taken, "routed": routed, "balances": balances, "targets": targets,
            "given": result["given"], "released": result["released"], "shortfall": result["shortfall"]}


async def run_escrow(db: AsyncSession, ctx: FinContext, bond: FinBond, on: datetime.date) -> FinEscrowRun:
    f = await escrow_figures(db, ctx, bond, on)
    banks = await _banks(db, bond)
    moves: Dict[str, Decimal] = {}

    def move(key: str, amount: Decimal) -> None:
        head = banks[key].account_head_id
        moves[head] = moves.get(head, ZERO) + amount

    move("operating", f["released"] - f["routed"])
    for key, amount in f["given"].items():
        move(key, amount)
    move("escrow", f["routed"] - f["released"] - sum(f["given"].values(), ZERO))
    if not any(moves.values()):
        raise bad_request("There is nothing in the escrow to move.")
    voucher = await propose(db, ctx, source="BOND", kind="CONTRA", fund_id=bond.fund_id, when=on, reference=bond.bond_no,
                            narration=f"Escrow of {bond.bond_no} up to {on.strftime('%d %b %Y')}",
                            lines=[entry(head, bond.function_id, debit=max(v, ZERO), credit=max(-v, ZERO)) for head, v in moves.items()])
    row = FinEscrowRun(tenant_id=ctx.tenant_id, bond_id=bond.id, run_date=on, collections_from=f["from"], collected=f["collected"],
                       routed=f["routed"], to_interest=f["given"]["interest"], to_sinking=f["given"]["sinking"],
                       to_reserve=f["given"]["reserve"], released=f["released"], shortfall=f["shortfall"], voucher_id=voucher.id,
                       created_by=ctx.username)
    db.add(row)
    audit(db, ctx, "ESCROW_RUN", "bond", bond.id, None, {"on": str(on), "collected": float(f["collected"])})
    await db.flush()
    return row


def _numbers(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_numbers(v) for v in value]
    return value


async def detail(db: AsyncSession, ctx: FinContext, bond: FinBond) -> Dict:
    dues, items, vouchers = await _parts(db, ctx.tenant_id, [bond])
    f = _figures(bond, dues, items, vouchers)
    status = _status(bond, f)
    approvals = (await db.execute(select(FinBondApproval).where(FinBondApproval.bond_id == bond.id)
                                  .order_by(FinBondApproval.approved_on))).scalars().all()
    banks = await _banks(db, bond)
    heads = await named(db, FinAccountHead, [bond.liability_head_id, bond.interest_head_id] + [b.account_head_id for b in banks.values()])
    uses = await _uses(db, ctx.tenant_id, bond.id)
    runs, seen = await _runs(db, bond.id)
    covenants = (await db.execute(select(FinCovenant).where(FinCovenant.bond_id == bond.id)
                                  .order_by(FinCovenant.done_on.isnot(None), FinCovenant.due_on))).scalars().all()
    incentive = await db.scalar(select(FinBondIncentive).where(FinBondIncentive.bond_id == bond.id))
    received = (await vouchers_by_id(db, [incentive.voucher_id])).get(incentive.voucher_id) if incentive else None
    pay = {}
    for i in items:
        if i.status in ("PAID", "PENDING") or (i.ref_id, i.kind) not in pay:
            pay[(i.ref_id, i.kind)] = i.status
    escrow = None
    if f["state"] == "posted":
        held = {k: await _balance(db, ctx.tenant_id, banks[k].account_head_id, today()) for k in ("escrow", "interest", "sinking", "reserve")}
        year_in = await collected(db, ctx.tenant_id, bond, today() - YEAR + datetime.timedelta(days=1), today())
        ahead = debt_of(f, today())
        ratio = round(float(year_in / ahead), 2) if ahead > 0 else None
        escrow = {"balances": held, "reserveShort": max(bond.reserve_required - held["reserve"], ZERO), "collectedYear": year_in,
                  "serviceYear": ahead, "coverage": ratio, "coverageMinimum": bond.coverage_minimum,
                  "coverageMet": None if ratio is None else ratio >= float(bond.coverage_minimum)}
    have = {a.kind for a in approvals}
    manage, approve = ctx.can("bonds.manage"), ctx.can("bonds.approve")
    used = sum((u.amount for u, _, _, _ in uses), ZERO)
    percent = (await get_setting(db, ctx.tenant_id, "oversight.bondIncentive"))["GREEN" if bond.green else "NORMAL"]
    return _numbers({
        **_row(bond, f), "purpose": bond.purpose, "couponMonths": bond.coupon_months, "redemptionInstalments": bond.redemption_instalments,
        "merchantBanker": bond.merchant_banker, "exchange": bond.exchange, "isin": bond.isin, "redeemed": f["redeemed"],
        "interestPaid": f["interestPaid"], "reserveRequired": bond.reserve_required, "pledged": [MODULES[c].name for c in bond.pledged_modules.split(",")],
        "routeCollections": bond.route_collections, "coverageMinimum": bond.coverage_minimum, "voucher": voucher_ref(vouchers.get(bond.voucher_id)),
        "accounts": {k: f"{heads[b.account_head_id].name} ····{b.account_number[-4:]}" for k, b in banks.items()},
        "liabilityAccount": f"{heads[bond.liability_head_id].code} {heads[bond.liability_head_id].name}",
        "interestAccount": f"{heads[bond.interest_head_id].code} {heads[bond.interest_head_id].name}",
        "approvals": [{"kind": a.kind, "kindName": APPROVALS[a.kind], "reference": a.reference, "date": a.approved_on} for a in approvals],
        "schedule": [{"number": d.number, "dueOn": d.due_on, "principal": d.principal, "interest": d.interest,
                      "principalStatus": pay.get((d.id, "BONDPRIN")), "interestStatus": pay.get((d.id, "BONDINT"))} for d in f["dues"]],
        "uses": [{"project": u.project, "amount": u.amount, "accountName": head.name, "spentOn": v.voucher_date, "voucher": voucher_ref(v)}
                 for u, _, v, head in uses],
        "used": used, "unused": max(bond.amount - used, ZERO), "escrow": escrow,
        "runs": [{"on": r.run_date, "from": r.collections_from, "collected": r.collected, "routed": r.routed, "interest": r.to_interest,
                  "sinking": r.to_sinking, "reserve": r.to_reserve, "released": r.released, "shortfall": r.shortfall,
                  "voucher": voucher_ref(seen.get(r.voucher_id)), "state": state_of(seen.get(r.voucher_id))} for r in reversed(runs)][:24],
        "covenants": [{"id": c.id, "kind": c.kind, "title": c.title, "toWhom": c.to_whom, "dueOn": c.due_on, "repeatMonths": c.repeat_months,
                       "doneOn": c.done_on, "reference": c.reference, "overdue": c.done_on is None and c.due_on < today()} for c in covenants],
        "incentive": None if incentive is None else {"id": incentive.id, "percent": incentive.rate_percent, "amount": incentive.amount,
                                                     "claimedOn": incentive.claimed_on, "reference": incentive.reference,
                                                     "state": state_of(received) if received else None, "voucher": voucher_ref(received)},
        "incentiveDue": money(bond.amount * Decimal(str(percent)) / 100), "incentivePercent": percent,
        "can": {"approve": status == "PROPOSED" and approve, "issue": status == "PROPOSED" and approve and {"COUNCIL", "STATE"} <= have,
                "drop": status == "PROPOSED" and approve, "use": status in ("OUTSTANDING", "REDEEMED") and manage and used < bond.amount,
                "run": status == "OUTSTANDING" and manage, "covenant": status != "DROPPED" and manage,
                "claim": status in ("OUTSTANDING", "REDEEMED") and incentive is None and approve,
                "receive": bool(incentive and state_of(received) == "gone" or incentive and incentive.voucher_id is None) and manage},
    })


def debt_of(f: Dict, as_of: datetime.date) -> Decimal:
    return sum(((ZERO if (d.id, "BONDPRIN") in f["paid"] else d.principal) + (ZERO if (d.id, "BONDINT") in f["paid"] else d.interest)
                for d in f["dues"] if d.due_on <= as_of + YEAR), ZERO)


# ------------------------------------------------------------------------------------------------
# Register, approvals and issue
# ------------------------------------------------------------------------------------------------

@router.get("/bonds")
async def list_bonds(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bonds.view")
    stmt = select(FinBond).where(FinBond.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinBond.bond_no.ilike(like), FinBond.name.ilike(like), FinBond.isin.ilike(like), FinBond.trustee.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinBond.bond_no.desc()), skip, limit)
    parts = await _parts(db, ctx.tenant_id, [b for b, in rows])
    return _numbers(page([_row(b, _figures(b, *parts)) for b, in rows], total, skip, limit))


async def propose_bond(db: AsyncSession, ctx: FinContext, p: BondIn) -> FinBond:
    await function_of(db, ctx, p.function_id)
    await head_of(db, ctx, p.liability_head_id, "the account the bonds are owed in", "LIABILITY")
    await head_of(db, ctx, p.interest_head_id, "the interest expense account", "EXPENSE")
    proceeds = await bank_of(db, ctx, p.proceeds_bank_id)
    for key in ("escrow", "interest", "reserve", "sinking", "operating"):
        await bank_of(db, ctx, getattr(p, f"{key}_bank_id"), proceeds.fund_id)
    held = [p.escrow_bank_id, p.interest_bank_id, p.reserve_bank_id, p.sinking_bank_id]
    if len(set(held)) != 4 or {p.operating_bank_id, p.proceeds_bank_id} & set(held):
        raise bad_request("The escrow, interest, reserve and sinking fund accounts are four accounts of their own.")
    modules = [m.strip().upper() for m in p.pledged_modules.split(",") if m.strip()]
    if not modules or any(m not in MODULES for m in modules):
        raise bad_request(f"Revenue can be pledged from: {', '.join(MODULES)}.")
    if p.tenor_years * 12 % p.coupon_months:
        raise bad_request("The term has to be a whole number of coupon periods.")
    if p.redemption_instalments > p.tenor_years * 12 // p.coupon_months:
        raise bad_request("There are not that many coupon dates to repay on.")
    others = (await db.execute(select(FinBond).where(FinBond.tenant_id == ctx.tenant_id, FinBond.status != "DROPPED"))).scalars().all()
    for other in others:
        if set(held) & {other.escrow_bank_id, other.interest_bank_id, other.reserve_bank_id, other.sinking_bank_id}:
            raise conflict(f"{other.bond_no} already uses one of those accounts. Each bond's escrow keeps its own money.")
    row = FinBond(tenant_id=ctx.tenant_id, bond_no=f"BD-{await next_number(db, ctx.tenant_id, 'bond'):04d}", fund_id=proceeds.fund_id,
                  created_by=ctx.username, **{**p.model_dump(), "pledged_modules": ",".join(modules)})
    db.add(row)
    await db.flush()
    audit(db, ctx, "BOND_PROPOSED", "bond", row.id, None, {"bondNo": row.bond_no, "amount": float(row.amount)})
    return row


@router.post("/bonds", status_code=201)
async def create_bond(payload: BondIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.manage")
    row = await propose_bond(db, ctx, payload)
    await db.commit()
    return await detail(db, ctx, row)


@router.get("/bonds/{bond_id}")
async def get_bond(bond_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bonds.view")
    return await detail(db, ctx, await _bond(db, ctx, bond_id))


async def _proposed(db: AsyncSession, ctx: FinContext, bond: FinBond) -> None:
    vouchers = await vouchers_by_id(db, [bond.voucher_id])
    if bond.status == "DROPPED" or _issued(bond, vouchers):
        raise conflict("This bond is no longer at the proposal stage.")


async def record_approval(db: AsyncSession, ctx: FinContext, bond: FinBond, p: BondApprovalIn) -> None:
    await _proposed(db, ctx, bond)
    if p.approved_on > today():
        raise bad_request("An approval cannot be dated in the future.")
    db.add(FinBondApproval(tenant_id=ctx.tenant_id, bond_id=bond.id, recorded_by=ctx.username, **p.model_dump()))
    audit(db, ctx, "BOND_APPROVAL", "bond", bond.id, None, {"kind": p.kind, "reference": p.reference})
    await db.flush()


@router.post("/bonds/{bond_id}/approvals", status_code=201)
async def add_approval(bond_id: str, payload: BondApprovalIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.approve")
    bond = await _bond(db, ctx, bond_id, lock=True)
    await record_approval(db, ctx, bond, payload)
    await db.commit()
    return await detail(db, ctx, bond)


async def issue_bond(db: AsyncSession, ctx: FinContext, bond: FinBond, p: BondIssueIn) -> Optional[FinVoucher]:
    await _proposed(db, ctx, bond)
    approvals = (await db.execute(select(FinBondApproval).where(FinBondApproval.bond_id == bond.id))).scalars().all()
    if not {"COUNCIL", "STATE"} <= {a.kind for a in approvals}:
        raise conflict("Record the Council resolution and the State government approval first.")
    if p.issue_date > today() or p.issue_date < max(a.approved_on for a in approvals):
        raise bad_request("A bond is issued after its approvals, up to today.")
    voucher = None
    if not p.already_in_books:
        proceeds = await bank_of(db, ctx, bond.proceeds_bank_id)
        voucher = await propose(db, ctx, source="BOND", kind="RECEIPT", fund_id=bond.fund_id, when=p.issue_date, reference=bond.bond_no,
                                narration=f"Issue of {bond.bond_no}: {bond.name}",
                                lines=[entry(proceeds.account_head_id, bond.function_id, debit=bond.amount),
                                       entry(bond.liability_head_id, bond.function_id, credit=bond.amount)])
    for old in (await db.execute(select(FinBondDue).where(FinBondDue.bond_id == bond.id))).scalars().all():
        await db.delete(old)  # the schedule of an issue whose voucher was thrown away
    for row in bond_schedule(bond.amount, bond.coupon_rate, p.issue_date, bond.tenor_years, bond.coupon_months, bond.redemption_instalments):
        db.add(FinBondDue(tenant_id=ctx.tenant_id, bond_id=bond.id, **row))
    bond.status, bond.issue_date, bond.isin, bond.voucher_id = "ISSUED", p.issue_date, p.isin, voucher.id if voucher else None
    audit(db, ctx, "BOND_ISSUED", "bond", bond.id, None, {"on": str(p.issue_date)})
    await db.flush()
    return voucher


@router.post("/bonds/{bond_id}/issue")
async def issue(bond_id: str, payload: BondIssueIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.approve")
    bond = await _bond(db, ctx, bond_id, lock=True)
    await issue_bond(db, ctx, bond, payload)
    await db.commit()
    return await detail(db, ctx, bond)


@router.post("/bonds/{bond_id}/drop")
async def drop(bond_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.approve")
    bond = await _bond(db, ctx, bond_id, lock=True)
    await _proposed(db, ctx, bond)
    bond.status = "DROPPED"
    audit(db, ctx, "BOND_DROPPED", "bond", bond.id, None, {"reason": payload.reason})
    await db.commit()
    return await detail(db, ctx, bond)


# ------------------------------------------------------------------------------------------------
# Use of the money raised
# ------------------------------------------------------------------------------------------------

async def _free_spending(db: AsyncSession, ctx: FinContext, bond: FinBond):
    taken = [u.voucher_line_id for u, _, _, _ in await _uses(db, ctx.tenant_id)]
    return (select(FinVoucherLine, FinVoucher, FinAccountHead).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
            .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.fund_id == bond.fund_id,
                   FinVoucher.voucher_type.notin_(("OPENING", "CLOSING")), FinVoucher.reversal_of_id.is_(None),
                   FinVoucher.reversed_by_id.is_(None), FinVoucherLine.debit > 0, spendable_heads(),
                   FinVoucher.voucher_date >= bond.issue_date, FinVoucherLine.id.notin_(taken or [""])))


@router.get("/bonds/{bond_id}/spending")
async def spending(bond_id: str, search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                   ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bonds.view")
    bond = await _bond(db, ctx, bond_id)
    if not bond.issue_date:
        return page([], 0, skip, limit)
    stmt = await _free_spending(db, ctx, bond)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinVoucher.voucher_no.ilike(like), FinVoucher.narration.ilike(like), FinAccountHead.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinVoucher.voucher_date.desc()), skip, limit)
    return page([{"id": line.id, "date": v.voucher_date, "voucherNo": v.voucher_no, "narration": v.narration, "accountName": head.name,
                  "amount": float(line.debit)} for line, v, head in rows], total, skip, limit)


async def use_proceeds(db: AsyncSession, ctx: FinContext, bond: FinBond, p: BondUseIn) -> None:
    dues, items, vouchers = await _parts(db, ctx.tenant_id, [bond])
    if _issued(bond, vouchers) != "posted":
        raise conflict("The bond is not yet issued in the books.")
    ids = list(dict.fromkeys(p.voucher_line_ids))
    found = (await db.execute((await _free_spending(db, ctx, bond)).where(FinVoucherLine.id.in_(ids)))).all()
    if len(found) != len(ids):
        raise conflict("Something chosen is no longer free. Refresh and choose again.")
    used = sum((u.amount for u, _, _, _ in await _uses(db, ctx.tenant_id, bond.id)), ZERO)
    total = sum((line.debit for line, _, _ in found), ZERO)
    if total > bond.amount - used:
        raise bad_request(f"The spending chosen is ₹{total:,.2f} but only ₹{bond.amount - used:,.2f} of the issue is unused.")
    for line, _, _ in found:
        db.add(FinBondUse(tenant_id=ctx.tenant_id, bond_id=bond.id, voucher_line_id=line.id, project=p.project, amount=line.debit,
                          created_by=ctx.username))
    audit(db, ctx, "BOND_USE", "bond", bond.id, None, {"project": p.project, "amount": float(total)})
    await db.flush()


@router.post("/bonds/{bond_id}/uses", status_code=201)
async def add_use(bond_id: str, payload: BondUseIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.manage")
    bond = await _bond(db, ctx, bond_id, lock=True)
    await use_proceeds(db, ctx, bond, payload)
    await db.commit()
    return await detail(db, ctx, bond)


# ------------------------------------------------------------------------------------------------
# Escrow, covenants and the incentive
# ------------------------------------------------------------------------------------------------

@router.get("/bonds/{bond_id}/escrow")
async def preview(bond_id: str, on: datetime.date = Query(...), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("bonds.view")
    return _numbers(await escrow_figures(db, ctx, await _bond(db, ctx, bond_id), on))


@router.post("/bonds/{bond_id}/escrow", status_code=201)
async def run(bond_id: str, payload: DateIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.manage")
    bond = await _bond(db, ctx, bond_id, lock=True)
    row = await run_escrow(db, ctx, bond, payload.on)
    await db.commit()
    voucher = await db.scalar(select(FinVoucher).where(FinVoucher.id == row.voucher_id))
    return {"number": voucher.draft_no, "shortfall": float(row.shortfall)}


async def add_covenant_row(db: AsyncSession, ctx: FinContext, bond: FinBond, p: CovenantIn) -> None:
    db.add(FinCovenant(tenant_id=ctx.tenant_id, bond_id=bond.id, **p.model_dump()))
    audit(db, ctx, "BOND_COVENANT", "bond", bond.id, None, {"title": p.title, "due": str(p.due_on)})
    await db.flush()


@router.post("/bonds/{bond_id}/covenants", status_code=201)
async def add_covenant(bond_id: str, payload: CovenantIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.manage")
    bond = await _bond(db, ctx, bond_id, lock=True)
    if bond.status == "DROPPED":
        raise conflict("This bond was dropped.")
    await add_covenant_row(db, ctx, bond, payload)
    await db.commit()
    return await detail(db, ctx, bond)


@router.post("/covenants/{covenant_id}/done")
async def covenant_done(covenant_id: str, payload: CovenantDoneIn, ctx: FinContext = Depends(fin_context),
                        db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.manage")
    row = await db.scalar(select(FinCovenant).where(FinCovenant.tenant_id == ctx.tenant_id, FinCovenant.id == covenant_id).with_for_update())
    if row is None:
        raise not_found("This entry was not found.")
    if row.done_on:
        raise conflict("This is already marked done.")
    if payload.done_on > today():
        raise bad_request("It cannot be done in the future.")
    row.done_on, row.reference, row.done_by = payload.done_on, payload.reference, ctx.username
    if row.repeat_months:
        db.add(FinCovenant(tenant_id=ctx.tenant_id, bond_id=row.bond_id, kind=row.kind, title=row.title, to_whom=row.to_whom,
                           due_on=add_months(row.due_on, row.repeat_months), repeat_months=row.repeat_months))
    audit(db, ctx, "BOND_COVENANT_DONE", "bond", row.bond_id, None, {"title": row.title, "reference": payload.reference})
    await db.commit()
    return await detail(db, ctx, await _bond(db, ctx, row.bond_id))


async def claim_incentive(db: AsyncSession, ctx: FinContext, bond: FinBond, p: IncentiveIn) -> FinBondIncentive:
    dues, items, vouchers = await _parts(db, ctx.tenant_id, [bond])
    if _issued(bond, vouchers) != "posted":
        raise conflict("The incentive is claimed once the issue is in the books.")
    if await db.scalar(select(FinBondIncentive.id).where(FinBondIncentive.bond_id == bond.id)):
        raise conflict("The incentive for this bond is already claimed.")
    if p.claimed_on > today() or p.claimed_on < bond.issue_date:
        raise bad_request("The claim is dated from the issue up to today.")
    percent = Decimal(str((await get_setting(db, ctx.tenant_id, "oversight.bondIncentive"))["GREEN" if bond.green else "NORMAL"]))
    row = FinBondIncentive(tenant_id=ctx.tenant_id, bond_id=bond.id, rate_percent=percent, amount=money(bond.amount * percent / 100),
                           claimed_on=p.claimed_on, reference=p.reference, created_by=ctx.username)
    db.add(row)
    audit(db, ctx, "BOND_INCENTIVE", "bond", bond.id, None, {"amount": float(row.amount)})
    await db.flush()
    return row


@router.post("/bonds/{bond_id}/incentive", status_code=201)
async def claim(bond_id: str, payload: IncentiveIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.approve")
    bond = await _bond(db, ctx, bond_id, lock=True)
    await claim_incentive(db, ctx, bond, payload)
    await db.commit()
    return await detail(db, ctx, bond)


@router.post("/bonds/{bond_id}/incentive/receipt")
async def receive(bond_id: str, payload: IncentiveReceiptIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("bonds.manage")
    bond = await _bond(db, ctx, bond_id, lock=True)
    row = await db.scalar(select(FinBondIncentive).where(FinBondIncentive.bond_id == bond.id))
    if row is None:
        raise conflict("Claim the incentive first.")
    if row.voucher_id and state_of((await vouchers_by_id(db, [row.voucher_id])).get(row.voucher_id)) != "gone":
        raise conflict("The receipt is already recorded.")
    if payload.received_on > today() or payload.received_on < row.claimed_on:
        raise bad_request("It is received from the claim up to today.")
    bank = await bank_of(db, ctx, payload.bank_account_id, bond.fund_id)
    await head_of(db, ctx, payload.income_head_id, "the income account for the incentive", "INCOME")
    voucher = await propose(db, ctx, source="BOND", kind="RECEIPT", fund_id=bond.fund_id, when=payload.received_on, reference=row.reference,
                            narration=f"Incentive on {bond.bond_no}",
                            lines=[entry(bank.account_head_id, bond.function_id, debit=row.amount),
                                   entry(payload.income_head_id, bond.function_id, credit=row.amount)])
    row.voucher_id, row.received_on = voucher.id, payload.received_on
    await db.commit()
    return await detail(db, ctx, bond)


@router.get("/bonds/{bond_id}/export")
async def export(bond_id: str, kind: str = Query("schedule", pattern="^(schedule|use|covenants|escrow)$"),
                 ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The files sent to the trustee and the exchange: schedule, use of the money (the green report), calendar and escrow."""
    ctx.require("bonds.view")
    bond = await _bond(db, ctx, bond_id)
    d = await detail(db, ctx, bond)
    notes = (["SAMPLE CHART - not the city's official books"] if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE" else [])
    notes.append(f"{bond.bond_no} {bond.name}{' (green bond)' if bond.green else ''}")
    if kind == "schedule":
        head = ["number", "due", "principal", "interest", "principalStatus", "interestStatus"]
        body = [[s["number"], s["dueOn"], f"{s['principal']:.2f}", f"{s['interest']:.2f}", s["principalStatus"] or "", s["interestStatus"] or ""]
                for s in d["schedule"]]
    elif kind == "use":
        head = ["project", "account", "spentOn", "voucher", "amount"]
        body = [[u["project"], u["accountName"], u["spentOn"], u["voucher"]["number"], f"{u['amount']:.2f}"] for u in d["uses"]]
        body.append(["Used", "", "", "", f"{d['used']:.2f}"])
        body.append(["Not yet used", "", "", "", f"{d['unused']:.2f}"])
    elif kind == "covenants":
        head = ["kind", "title", "to", "due", "done", "reference"]
        body = [[c["kind"], c["title"], c["toWhom"] or "", c["dueOn"], c["doneOn"] or "", c["reference"] or ""] for c in d["covenants"]]
    else:
        head = ["on", "from", "collected", "routed", "interest", "sinking", "reserve", "released", "shortfall", "voucher"]
        body = [[r["on"], r["from"]] + [f"{r[k]:.2f}" for k in ("collected", "routed", "interest", "sinking", "reserve", "released", "shortfall")]
                + [r["voucher"]["number"] if r["voucher"] else ""] for r in d["runs"]]
    return csv_response(f"{bond.bond_no}-{kind}.csv", head, body, notes)


# ------------------------------------------------------------------------------------------------
# Interest and redemption through payment orders
# ------------------------------------------------------------------------------------------------

async def _dues_waiting(kind, db, ctx, search, ids, skip, limit):
    amount = FinBondDue.principal if kind == "BONDPRIN" else FinBondDue.interest
    reversing = select(FinVoucher.reversal_of_id).where(FinVoucher.reversal_of_id.isnot(None), FinVoucher.status.in_(("DRAFT", "SUBMITTED")))
    posted = select(FinVoucher.id).where(FinVoucher.status == "POSTED", FinVoucher.reversed_by_id.is_(None), FinVoucher.id.notin_(reversing))
    stmt = (select(FinBondDue, FinBond, FinFund).join(FinBond, FinBond.id == FinBondDue.bond_id).join(FinFund, FinFund.id == FinBond.fund_id)
            .where(FinBondDue.tenant_id == ctx.tenant_id, FinBond.status == "ISSUED", amount > 0, FinBondDue.due_on <= today() + DUE_AHEAD,
                   or_(FinBond.voucher_id.is_(None), FinBond.voucher_id.in_(posted)), FinBondDue.id.notin_(_taken(ctx, kind))))
    if ids is not None:
        stmt = stmt.where(FinBondDue.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinBond.bond_no.ilike(_like(search)), FinBond.name.ilike(_like(search)), FinBond.trustee.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinBondDue.due_on, FinBond.bond_no), skip, limit)
    what, where = ("Redemption", "sinking fund") if kind == "BONDPRIN" else ("Interest", "interest payment account")
    return [{"kind": kind, "refId": d.id, "reference": f"{bond.bond_no} #{d.number}", "payee": bond.trustee,
             "detail": f"{what} due {d.due_on.strftime('%d %b %Y')}; pay from the {where}",
             "amount": float(d.principal if kind == "BONDPRIN" else d.interest), "date": d.due_on, "fund": fund,
             "headId": bond.liability_head_id if kind == "BONDPRIN" else bond.interest_head_id, "functionId": bond.function_id,
             "vendor": None, "named": True, "challan": True} for d, bond, fund in rows], total


async def _principal_waiting(db, ctx, search, ids, skip, limit):
    return await _dues_waiting("BONDPRIN", db, ctx, search, ids, skip, limit)


async def _interest_waiting(db, ctx, search, ids, skip, limit):
    return await _dues_waiting("BONDINT", db, ctx, search, ids, skip, limit)


async def _still(db, ctx, item) -> Optional[str]:
    bond = await db.scalar(select(FinBond).join(FinBondDue, FinBondDue.bond_id == FinBond.id).where(FinBondDue.id == item.ref_id))
    state = _issued(bond, await vouchers_by_id(db, [bond.voucher_id]))
    return None if state == "posted" else f"{item.reference}: the bond issue is no longer in the books."


WAITING["BONDPRIN"], WAITING["BONDINT"] = _principal_waiting, _interest_waiting
STILL_PAYABLE["BONDPRIN"] = STILL_PAYABLE["BONDINT"] = _still


async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    bond = await db.scalar(select(FinBond).where(FinBond.tenant_id == ctx.tenant_id, FinBond.voucher_id == voucher.id))
    if bond:
        paid = await db.scalar(select(FinPaymentItem.id).where(
            FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind.in_(("BONDPRIN", "BONDINT")),
            FinPaymentItem.status.in_(("PENDING", "PAID")),
            FinPaymentItem.ref_id.in_(select(FinBondDue.id).where(FinBondDue.bond_id == bond.id))).limit(1))
        runs, seen = await _runs(db, bond.id)
        if paid or any(state_of(seen.get(r.voucher_id)) != "gone" for r in runs) or await _uses(db, ctx.tenant_id, bond.id):
            return f"{bond.bond_no} has payments, escrow passes or spending against it. Undo those first."
    used = await db.scalar(select(FinBond.bond_no).join(FinBondUse, FinBondUse.bond_id == FinBond.id)
                           .join(FinVoucherLine, FinVoucherLine.id == FinBondUse.voucher_line_id)
                           .where(FinBondUse.tenant_id == ctx.tenant_id, FinVoucherLine.voucher_id == voucher.id).limit(1))
    if used:
        return f"This spending is reported as paid from bond {used}."
    return None


REVERSAL_GUARDS.append(_reversal_guard)

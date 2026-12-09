"""
Credit rating readiness (FIN-F28). The data pack is read from the ledger, the registers and the modules: accounts by year, own
revenue and collections, debt and its servicing, budget performance, governance and the health indicators. Each rating exercise
keeps the pack exactly as it was sent, the agency's queries with their answers, and the rating given. No connection to a rating
agency or exchange is built (E-28).
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAuditPara, FinBankAccount, FinLoan, FinPeriod, FinPublication, FinRating, FinRatingQuery,
    FinReconciliation, FinVoucher, FinYear, FinYearClose,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import RatingAnswerIn, RatingIn, RatingQueryIn, RatingResultIn
from . import bonds, budget, insights, treasury
from .common import FinContext, audit, csv_response, fin_context, get_setting, next_number
from .links import ZERO, state_of, vouchers_by_id
from .statements import _chart, _nets, _position, _within

router = APIRouter()


def _amount(value) -> float:
    """Amounts stay numbers: the screen writes them the Indian way and the file keeps them plain."""
    return float(value)


def _section(key: str, title: str, columns: List[str], rows: List[List], note: str = "") -> Dict:
    return {"key": key, "title": title, "columns": columns, "rows": rows, "note": note}


async def build_pack(db: AsyncSession, ctx: FinContext) -> Dict:
    now = today()
    years = (await db.execute(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.start_date <= now)
                              .order_by(FinYear.start_date.desc()).limit(5))).scalars().all()
    years = list(reversed(years))
    chart = await _chart(db, ctx)
    publications = (await db.execute(select(FinPublication).where(FinPublication.tenant_id == ctx.tenant_id,
                                                                  FinPublication.status == "PUBLISHED")
                                     .order_by(FinPublication.year_code))).scalars().all()
    setup = await get_setting(db, ctx.tenant_id, "oversight.setup")
    accounts, revenue, collection, budgets = [], [], [], []
    for y in years:
        end = min(y.end_date, now)
        nets = await _nets(db, ctx, None, *_within(y.start_date, end))
        income = {h: -v for h, v in nets.items() if chart.by_id[h].head_type == "INCOME"}
        spent = sum((v for h, v in nets.items() if chart.by_id[h].head_type == "EXPENSE"), ZERO)
        total = sum(income.values(), ZERO)
        owed, assets, surplus = await _position(db, ctx, chart, None, FinVoucher.voucher_date <= end)
        closed = await db.scalar(select(FinYearClose.id).where(FinYearClose.year_id == y.id, FinYearClose.status == "CLOSED").limit(1))
        audited = any(p.year_code == y.code and p.kind == "AUDITED" for p in publications)
        label = y.code + ("" if end == y.end_date else " to date")
        accounts.append([label, _amount(total), _amount(spent), _amount(total - spent), _amount(sum(assets.values(), ZERO)),
                         "Audited" if audited else "Closed, not audited" if closed else "Provisional"])
        own = total - insights._under(chart, income, setup.get("nonOwnIncome"))
        revenue.append([label, _amount(own), _amount(total - own), _amount(total), "—" if not total else f"{own / total * 100:.1f}%"])
        for c in await insights.collections(db, ctx.tenant_id, y.start_date, end):
            collection.append([label, c["name"], _amount(c["dueAtStart"]), _amount(c["billed"]), _amount(c["collected"]),
                               "—" if c["efficiency"] is None else f"{c['efficiency']}%"])
        if await budget.in_force(db, ctx.tenant_id, y.id):
            state = await budget.position(db, ctx.tenant_id, y)
            planned = {"INCOME": ZERO, "EXPENSE": ZERO}
            for (_, head_id, _f), v in state.items():
                kind = chart.by_id[head_id].head_type
                planned["INCOME" if kind == "INCOME" else "EXPENSE"] += v["budget"] + v["moved"]
            used = sum((v["actual"] for (_, h, _f), v in state.items() if chart.by_id[h].head_type != "INCOME"), ZERO)
            budgets.append([label, _amount(planned["INCOME"]), _amount(total), _amount(planned["EXPENSE"]), _amount(used),
                            "—" if not planned["EXPENSE"] else f"{used / planned['EXPENSE'] * 100:.1f}%"])

    # ---- debt ----------------------------------------------------------------------------------------------------
    loans = (await db.execute(select(FinLoan).where(FinLoan.tenant_id == ctx.tenant_id).order_by(FinLoan.loan_no))).scalars().all()
    dues, items, vouchers = await treasury._loan_parts(db, ctx.tenant_id, loans)
    debt, service = [], {}
    for loan in loans:
        f = treasury._loan_figures(loan, dues, items, vouchers)
        if f["state"] != "posted":
            continue
        debt.append([loan.loan_no, f"Loan from {loan.lender}", f"{float(loan.rate):g}%", _amount(loan.principal), _amount(f["outstanding"]),
                     str(f["overdue"])])
        paid = {(i.ref_id, i.kind) for i in items if i.status == "PAID"}
        for d in dues:
            if d.loan_id == loan.id:
                _add_service(service, d.due_on, ZERO if (d.id, "LOANPRIN") in paid else d.principal,
                             ZERO if (d.id, "LOANINT") in paid else d.interest, now)
    for line in await bonds.outstanding_bonds(db, ctx.tenant_id):
        bond = line["bond"]
        debt.append([bond.bond_no, bond.name, f"{float(bond.coupon_rate):g}%", _amount(bond.amount), _amount(line["outstanding"]), str(line["overdue"])])
        for d in line["dues"]:
            _add_service(service, d.due_on, ZERO if (d.id, "BONDPRIN") in line["paid"] else d.principal,
                         ZERO if (d.id, "BONDINT") in line["paid"] else d.interest, now)
    servicing = [[code, _amount(p), _amount(i), _amount(p + i)] for code, (p, i) in sorted(service.items())][:10]
    owed, _, _ = await _position(db, ctx, chart, None, FinVoucher.voucher_date <= now)
    groups: Dict[str, Decimal] = {}
    for head_id, value in owed.items():
        group = chart.group(chart.by_id[head_id])
        groups[group.name] = groups.get(group.name, ZERO) + value
    liabilities = [[name, _amount(value)] for name, value in sorted(groups.items()) if value]

    # ---- governance ----------------------------------------------------------------------------------------------
    open_months = await db.scalar(select(func.count(FinPeriod.id)).where(
        FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "OPEN", FinPeriod.end_date <= now - datetime.timedelta(days=7))) or 0
    paras = (await db.execute(select(FinAuditPara).where(FinAuditPara.tenant_id == ctx.tenant_id,
                                                         FinAuditPara.status.in_(("OPEN", "REPLIED"))))).scalars().all()
    banks = await db.scalar(select(func.count(FinBankAccount.id)).where(FinBankAccount.tenant_id == ctx.tenant_id,
                                                                        FinBankAccount.is_active.is_(True))) or 0
    reconciled = await db.scalar(select(func.count(func.distinct(FinReconciliation.bank_account_id))).where(
        FinReconciliation.tenant_id == ctx.tenant_id, FinReconciliation.status == "APPROVED")) or 0
    governance = [["Months ended and not closed", str(open_months)],
                  ["Audit queries and objections pending", str(len(paras))],
                  ["Amount under audit question", _amount(sum((p.amount - p.recovered for p in paras), ZERO))],
                  ["Bank accounts with an approved reconciliation", f"{reconciled} of {banks}"],
                  ["Accounts published", ", ".join(f"{p.year_code} {p.kind.lower()}" for p in publications) or "None"]]
    data = await insights.figures(db, ctx)
    result = await insights.health(db, ctx, data["values"])
    indicators = [[i["label"], "No data" if i["value"] is None else f"{i['value']}{'' if i['unit'] == '%' else ' '}{i['unit']}",
                   "—" if i["score"] is None else str(i["score"])] for i in result["indicators"]]

    sections = [
        _section("accounts", "Accounts by year", ["Year", "Income", "Expenditure", "Surplus", "Total assets", "Standing"], accounts,
                 "Only the years held in these books; earlier audited accounts are listed under governance."),
        _section("revenue", "Own revenue", ["Year", "Own revenue", "Grants and transfers", "Total income", "Own share"], revenue),
        _section("collections", "Collections", ["Year", "Module", "Owed at start", "Billed", "Collected", "Efficiency"], collection),
        _section("debt", "Borrowings", ["Number", "Borrowing", "Rate", "Original", "Outstanding", "Overdue instalments"], debt),
        _section("servicing", "Debt service ahead", ["Year", "Principal", "Interest", "Total"], servicing),
        _section("liabilities", "Liabilities today", ["Group", "Amount"], liabilities),
        _section("budget", "Budget performance", ["Year", "Income budget", "Income", "Spending budget", "Spending", "Used"], budgets),
        _section("governance", "Governance", ["Measure", "Position"], governance),
        _section("health", f"Financial Health Index: {result['score'] if result['score'] is not None else 'no data'}",
                 ["Indicator", "Value", "Score"], indicators),
    ]
    return {"asOf": now, "sample": await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE", "sections": sections}


def _add_service(service: Dict, due_on: datetime.date, principal: Decimal, interest: Decimal, now: datetime.date) -> None:
    if due_on < now or not (principal or interest):
        return
    start = due_on.year if due_on.month >= 4 else due_on.year - 1
    code = f"{start}-{(start + 1) % 100:02d}"
    was = service.get(code, (ZERO, ZERO))
    service[code] = (was[0] + principal, was[1] + interest)


def _file(pack: Dict, name: str, heading: str):
    body: List[List] = []
    for s in pack["sections"]:
        body += [[], [s["title"].upper()], s["columns"]]
        body += [[f"{v:.2f}" if isinstance(v, float) else v for v in row] for row in s["rows"]]
        if not s["rows"]:
            body.append(["None"])
    notes = (["SAMPLE CHART - not the city's official books"] if pack["sample"] else []) + [f"{heading}, figures as at {pack['asOf']}"]
    return csv_response(name, ["rating data pack"], body, notes)


@router.get("/rating/pack")
async def rating_pack(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The pack as the figures stand today: short fixed tables, one row per year, loan or measure."""
    ctx.require("rating.view")
    return await build_pack(db, ctx)


@router.get("/rating/pack/export")
async def export_pack(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rating.view")
    pack = await build_pack(db, ctx)
    return _file(pack, f"rating-pack-{pack['asOf']}.csv", "Credit rating data pack")


# ------------------------------------------------------------------------------------------------
# Rating exercises and the agency's queries
# ------------------------------------------------------------------------------------------------

def _row(r: FinRating, queries: List[FinRatingQuery]) -> Dict:
    mine = [q for q in queries if q.rating_id == r.id]
    waiting = [q for q in mine if q.answer is None]
    return {"id": r.id, "number": r.number, "agency": r.agency, "kind": r.kind, "requestedOn": r.requested_on, "status": r.status,
            "rating": r.rating, "outlook": r.outlook, "ratedOn": r.rated_on, "reviewDue": r.review_due, "packSentOn": r.pack_sent_on,
            "queries": len(mine), "unanswered": len(waiting),
            "overdue": sum(1 for q in waiting if q.due_on and q.due_on < today()),
            "reviewLate": bool(r.status == "RATED" and r.review_due and r.review_due < today())}


async def _queries(db: AsyncSession, ids: List[str]) -> List[FinRatingQuery]:
    return list((await db.execute(select(FinRatingQuery).where(FinRatingQuery.rating_id.in_(ids or [""]))
                                  .order_by(FinRatingQuery.asked_on))).scalars().all())


async def _rating(db: AsyncSession, ctx: FinContext, rating_id: str, lock: bool = False) -> FinRating:
    stmt = select(FinRating).where(FinRating.tenant_id == ctx.tenant_id, FinRating.id == rating_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This rating exercise was not found.")
    return row


async def rating_detail(db: AsyncSession, ctx: FinContext, r: FinRating) -> Dict:
    queries = await _queries(db, [r.id])
    manage = ctx.can("rating.manage")
    live = r.status == "IN_PROGRESS" and manage
    return {**_row(r, queries), "createdBy": r.created_by,
            "list": [{"id": q.id, "askedOn": q.asked_on, "question": q.question, "dueOn": q.due_on, "answer": q.answer,
                      "answeredOn": q.answered_on, "answeredBy": q.answered_by, "canAnswer": manage and q.answer is None} for q in queries],
            "can": {"send": live, "ask": manage and r.status != "CLOSED", "result": live and r.pack_sent_on is not None,
                    "close": manage and r.status != "CLOSED"}}


@router.get("/ratings")
async def list_ratings(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rating.view")
    stmt = select(FinRating).where(FinRating.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinRating.number.ilike(like), FinRating.agency.ilike(like), FinRating.rating.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinRating.requested_on.desc(), FinRating.number.desc()), skip, limit)
    queries = await _queries(db, [r.id for r, in rows])
    return page([_row(r, queries) for r, in rows], total, skip, limit)


async def open_rating(db: AsyncSession, ctx: FinContext, p: RatingIn) -> FinRating:
    if p.requested_on > today():
        raise bad_request("The request cannot be dated in the future.")
    row = FinRating(tenant_id=ctx.tenant_id, number=f"CR-{await next_number(db, ctx.tenant_id, 'rating'):04d}", created_by=ctx.username,
                    **p.model_dump())
    db.add(row)
    await db.flush()
    audit(db, ctx, "RATING_OPENED", "rating", row.id, None, {"agency": p.agency})
    return row


@router.post("/ratings", status_code=201)
async def add_rating(payload: RatingIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rating.manage")
    row = await open_rating(db, ctx, payload)
    await db.commit()
    return await rating_detail(db, ctx, row)


@router.get("/ratings/{rating_id}")
async def get_rating(rating_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rating.view")
    return await rating_detail(db, ctx, await _rating(db, ctx, rating_id))


async def send_pack(db: AsyncSession, ctx: FinContext, r: FinRating) -> None:
    """Keeps the figures exactly as they go to the agency."""
    if r.status != "IN_PROGRESS":
        raise conflict("This rating exercise is over.")
    r.pack_json, r.pack_sent_on = dumps(await build_pack(db, ctx)), today()
    audit(db, ctx, "RATING_PACK", "rating", r.id)
    await db.flush()


@router.post("/ratings/{rating_id}/pack")
async def freeze_pack(rating_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rating.manage")
    r = await _rating(db, ctx, rating_id, lock=True)
    await send_pack(db, ctx, r)
    await db.commit()
    return await rating_detail(db, ctx, r)


@router.get("/ratings/{rating_id}/pack/export")
async def export_sent_pack(rating_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rating.view")
    r = await _rating(db, ctx, rating_id)
    if not r.pack_json:
        raise not_found("No pack has been kept for this exercise yet.")
    return _file(loads(r.pack_json), f"{r.number}-pack.csv", f"Pack sent to {r.agency} on {r.pack_sent_on}")


async def add_query(db: AsyncSession, ctx: FinContext, r: FinRating, p: RatingQueryIn) -> FinRatingQuery:
    if r.status == "CLOSED":
        raise conflict("This rating exercise is closed.")
    if p.asked_on > today() or (p.due_on and p.due_on < p.asked_on):
        raise bad_request("A query is dated up to today, and answered after it is asked.")
    row = FinRatingQuery(tenant_id=ctx.tenant_id, rating_id=r.id, **p.model_dump())
    db.add(row)
    audit(db, ctx, "RATING_QUERY", "rating", r.id)
    await db.flush()
    return row


@router.post("/ratings/{rating_id}/queries", status_code=201)
async def new_query(rating_id: str, payload: RatingQueryIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rating.manage")
    r = await _rating(db, ctx, rating_id, lock=True)
    await add_query(db, ctx, r, payload)
    await db.commit()
    return await rating_detail(db, ctx, r)


async def answer_query(db: AsyncSession, ctx: FinContext, q: FinRatingQuery, text: str) -> None:
    if q.answer is not None:
        raise conflict("This query is answered.")
    q.answer, q.answered_on, q.answered_by = text, today(), ctx.username
    audit(db, ctx, "RATING_ANSWER", "rating", q.rating_id)
    await db.flush()


@router.post("/rating-queries/{query_id}/answer")
async def answer(query_id: str, payload: RatingAnswerIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rating.manage")
    q = await db.scalar(select(FinRatingQuery).where(FinRatingQuery.tenant_id == ctx.tenant_id, FinRatingQuery.id == query_id).with_for_update())
    if q is None:
        raise not_found("This query was not found.")
    await answer_query(db, ctx, q, payload.answer)
    await db.commit()
    return await rating_detail(db, ctx, await _rating(db, ctx, q.rating_id))


@router.post("/ratings/{rating_id}/result")
async def result(rating_id: str, payload: RatingResultIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rating.manage")
    r = await _rating(db, ctx, rating_id, lock=True)
    if r.status != "IN_PROGRESS" or r.pack_sent_on is None:
        raise conflict("A rating is recorded after the pack has gone to the agency.")
    if payload.rated_on > today() or payload.rated_on < r.requested_on:
        raise bad_request("The rating is dated from the request up to today.")
    if payload.review_due and payload.review_due <= payload.rated_on:
        raise bad_request("The next review comes after the rating.")
    r.status, r.rating, r.outlook, r.rated_on, r.review_due = "RATED", payload.rating, payload.outlook, payload.rated_on, payload.review_due
    audit(db, ctx, "RATING_GIVEN", "rating", r.id, None, {"rating": payload.rating, "outlook": payload.outlook})
    await db.commit()
    return await rating_detail(db, ctx, r)


@router.post("/ratings/{rating_id}/close")
async def close_rating(rating_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rating.manage")
    r = await _rating(db, ctx, rating_id, lock=True)
    if r.status == "CLOSED":
        raise conflict("This rating exercise is already closed.")
    r.status = "CLOSED"
    audit(db, ctx, "RATING_CLOSED", "rating", r.id)
    await db.commit()
    return await rating_detail(db, ctx, r)

"""
The money map: since the start of the financial year, where cash and bank money came from, which fund holds it, and what it
was spent on. Read from posted vouchers. Each voucher's movement of cash is shared among its other lines, grouped by the
top group of the chart they sit under (tax revenue, establishment expenses, loans and so on). Transfers between the city's
own cash and bank accounts move no money and are left out. Opening + came in - went out = held today, for each fund.
"""
import datetime
from decimal import Decimal
from typing import Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS
from app.core.module_kit import bad_request, today
from app.core.ptx_calc import money
from app.db.fin_models import FinFund, FinVoucher, FinVoucherLine, FinYear
from app.db.session import get_read_db
from .common import FinContext, fin_context
from .statements import _chart

router = APIRouter()
ZERO = Decimal("0.00")
TOP_HEADS = 6  # the largest accounts named under each group


@router.get("/money-map")
async def money_map(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cashbook.view")
    now = today()
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.start_date <= now, FinYear.end_date >= now))
    if year is None:
        raise bad_request("Open the current financial year first, under Setup, Financial years.")
    chart = await _chart(db, ctx)
    cash = {h.id for h in chart.by_id.values() if h.kind in CASH_KINDS}
    funds = {f.id: f for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id))).scalars().all()}

    rows = (await db.execute(
        select(FinVoucher.id, FinVoucher.voucher_type, FinVoucher.voucher_date, FinVoucher.fund_id, FinVoucherLine.account_head_id,
               FinVoucherLine.debit, FinVoucherLine.credit)
        .join(FinVoucherLine, FinVoucherLine.voucher_id == FinVoucher.id)
        .where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.voucher_date <= now))).all()

    opening: Dict[str, Decimal] = {}
    vouchers: Dict[str, Dict] = {}
    for vid, vtype, vdate, fund, head, debit, credit in rows:
        if head in cash and (vdate < year.start_date or vtype == "OPENING"):
            opening[fund] = opening.get(fund, ZERO) + debit - credit
            continue
        if vdate < year.start_date or vtype in ("OPENING", "CONTRA", "CLOSING"):
            continue
        v = vouchers.setdefault(vid, {"fund": fund, "cash": ZERO, "lines": []})
        if head in cash:
            v["cash"] += debit - credit
        else:
            v["lines"].append((head, debit - credit))

    flows: Dict[str, Dict] = {"in": {}, "out": {}}
    pots: Dict[str, Dict[str, Decimal]] = {}
    for v in vouchers.values():
        moved = v["cash"]
        if not moved:
            continue
        side = "in" if moved > 0 else "out"
        # money in is matched by credits elsewhere in the voucher, money out by debits
        weights = [(h, -amt if side == "in" else amt) for h, amt in v["lines"]]
        weights = [(h, w) for h, w in weights if w > 0]
        total = sum((w for _, w in weights), ZERO)
        pot = pots.setdefault(v["fund"], {"in": ZERO, "out": ZERO})
        pot[side] += abs(moved)
        if total <= 0:
            weights, total = [(None, abs(moved))], abs(moved)
        for head, w in weights:
            share = abs(moved) * w / total
            group = chart.by_code[chart.ancestors(chart.by_id[head])[-1]] if head else None
            key, name = (group.code, group.name) if group else ("OTHER", "Not matched to an account")
            if head and side == "in" and chart.by_id[head].kind == "RECEIVABLE":
                key, name = "DUES", "Dues collected"  # money owed to the city, paid in: property tax, water and other dues
            g = flows[side].setdefault(key, {"code": key, "name": name, "amount": ZERO, "byFund": {}, "heads": {}})
            g["amount"] += share
            g["byFund"][v["fund"]] = g["byFund"].get(v["fund"], ZERO) + share
            if head:
                g["heads"][head] = g["heads"].get(head, ZERO) + share

    def groups(side: str) -> List[Dict]:
        out = []
        for g in sorted(flows[side].values(), key=lambda x: -x["amount"]):
            heads = sorted(g["heads"].items(), key=lambda x: -x[1])[:TOP_HEADS]
            out.append({"code": g["code"], "name": g["name"], "amount": float(money(g["amount"])),
                        "byFund": {f: float(money(a)) for f, a in g["byFund"].items()},
                        "heads": [{"code": chart.by_id[h].code, "name": chart.by_id[h].name, "amount": float(money(a))} for h, a in heads]})
        return out

    fund_rows = []
    for fid in sorted(set(opening) | set(pots), key=lambda f: funds[f].code if f in funds else f):
        start = money(opening.get(fid, ZERO))
        p = pots.get(fid, {"in": ZERO, "out": ZERO})
        fund_rows.append({"id": fid, "code": funds[fid].code if fid in funds else "", "name": funds[fid].name if fid in funds else "Fund",
                          "opening": float(start), "cameIn": float(money(p["in"])), "wentOut": float(money(p["out"])),
                          "today": float(money(start + p["in"] - p["out"]))})
    held_start = sum((Decimal(str(f["opening"])) for f in fund_rows), ZERO)
    came = sum((Decimal(str(f["cameIn"])) for f in fund_rows), ZERO)
    went = sum((Decimal(str(f["wentOut"])) for f in fund_rows), ZERO)
    return {"from": year.start_date, "to": now, "yearCode": year.code, "opening": float(held_start), "cameIn": float(came),
            "wentOut": float(went), "today": float(held_start + came - went), "sources": groups("in"), "uses": groups("out"), "funds": fund_rows}

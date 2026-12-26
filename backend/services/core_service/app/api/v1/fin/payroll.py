"""
Payroll accounting (FIN-F15, interface I-12). Payroll is calculated in Module 8; until it exists its run arrives as a file (or the
same call from another system). A line may name the functionary and the office it is for. Finance checks the establishment budget, a second person passes the run into the books by
function, functionary and office, salaries and deductions are paid through payment orders, and the paid status goes back to Payroll.
"""
import re
import uuid
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinAdvance, FinAdvanceRecovery, FinFunction, FinFund, FinPayment, FinPaymentItem, FinPayrollDue, FinPayrollLine,
    FinPayrollNet, FinPayrollRun, FinVoucher,
)
from app.db.fin_office_models import FinFunctionary, FinOffice, FinPayrollLineCode
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import OptionalRemark, PayrollIn, PayrollSetupIn, ReasonBody
from .advances import amounts as advance_amounts
from .budget import enforce, shortfalls
from .codes import offices
from .common import FinContext, audit, csv_response, fin_context, get_setting, next_number, read_csv, set_setting
from .links import ZERO, entry, fund_of, head_of, month_name, named, propose, voucher_ref, vouchers_by_id
from .payments import STILL_PAYABLE, WAITING, _like, _taken
from .vendors import IFSC_PATTERN, mask
from .vouchers import POSTED_HOOKS, REVERSAL_GUARDS, limit_blocker, post_voucher, submit_voucher

router = APIRouter()


# ------------------------------------------------------------------------------------------------
# Setup: the salary payable account and the deductions Payroll may send
# ------------------------------------------------------------------------------------------------

async def _setup(db: AsyncSession, ctx: FinContext) -> Dict:
    value = await get_setting(db, ctx.tenant_id, "payroll.setup") or {}
    deductions = value.get("deductions", [])
    heads = await named(db, FinAccountHead, [value.get("salaryPayableHeadId")] + [d["headId"] for d in deductions])

    def view(head_id):
        head = heads.get(head_id)
        return {"id": head.id, "code": head.code, "name": head.name} if head else None

    return {"salaryPayableHead": view(value.get("salaryPayableHeadId")),
            "deductions": [{**d, "head": view(d["headId"])} for d in deductions]}


@router.get("/payroll/setup")
async def payroll_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payroll.view")
    return await _setup(db, ctx)


@router.put("/payroll/setup")
async def save_payroll_setup(payload: PayrollSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.setup")
    payable = await head_of(db, ctx, payload.salary_payable_head_id, "the account salaries are owed in", "LIABILITY")
    seen = set()
    for d in payload.deductions:
        d.code = d.code.upper()
        if d.code in seen or d.code.startswith("ADV-"):
            raise bad_request(f"Deduction code {d.code} is used twice, or is kept for advances.")
        seen.add(d.code)
        await head_of(db, ctx, d.head_id, f"the account for deduction {d.code}", "LIABILITY", "INCOME")
        if d.remit and not d.payee.strip():
            raise bad_request(f"Say who deduction {d.code} is paid to.")
    value = {"salaryPayableHeadId": payable.id, "deductions": [d.model_dump(by_alias=True) for d in payload.deductions]}
    set_setting(db, ctx.tenant_id, "payroll.setup", value, ctx.username, "Payroll accounts changed")
    audit(db, ctx, "PAYROLL_SETUP", "settings", None, None, {"deductions": len(payload.deductions)})
    await db.commit()
    return await _setup(db, ctx)


# ------------------------------------------------------------------------------------------------
# Reading a run
# ------------------------------------------------------------------------------------------------

async def read_run(db: AsyncSession, ctx: FinContext, p: PayrollIn) -> Dict:
    """The file turned into lines and employees, every row checked and the totals proved. Raises with everything wrong."""
    fund = await fund_of(db, ctx, p.fund_id)
    setup = await get_setting(db, ctx.tenant_id, "payroll.setup") or {}
    if not setup.get("salaryPayableHeadId"):
        raise bad_request("Set up the payroll accounts first.")
    codes = {d["code"]: d for d in setup.get("deductions", [])}
    try:
        rows = read_csv(p.csv, ["type", "function", "amount"])
    except ValueError as exc:
        raise bad_request(str(exc))
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id))).scalars().all()}
    functions = {f.code: f for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == ctx.tenant_id,
                                                                                FinFunction.is_active.is_(True)))).scalars().all()}
    advances = {a.number: a for a in (await db.execute(select(FinAdvance).where(
        FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.fund_id == fund.id, FinAdvance.status == "APPROVED"))).scalars().all()}
    owed = await advance_amounts(db, ctx.tenant_id, [a.id for a in advances.values()])
    people = {f.code: f.id for f in (await db.execute(select(FinFunctionary).where(FinFunctionary.tenant_id == ctx.tenant_id,
                                                                                  FinFunctionary.is_active.is_(True)))).scalars().all()}
    known = await offices(db, ctx.tenant_id)
    own = {o.code: o for o in known.by_id.values() if o.is_active} if known.used_on(today()) else {}
    compulsory = (await get_setting(db, ctx.tenant_id, "codes.rules"))["functionary"] == "REQUIRED"
    lines, employees, errors, recovering = [], [], [], {}
    seen = set()
    for number, r in enumerate(rows, start=2):
        kind, account = r["type"].upper(), r.get("account", "").strip().upper()
        function = functions.get(r["function"].upper())
        try:
            amount = money(r["amount"].replace(",", ""))
        except (ValueError, ArithmeticError):
            amount = ZERO
        if kind not in ("EARNING", "EMPLOYER", "DEDUCTION", "NET"):
            errors.append(f"Row {number}: type is EARNING, EMPLOYER, DEDUCTION or NET.")
        elif function is None:
            errors.append(f"Row {number}: function {r['function'] or '(blank)'} was not found.")
        elif amount <= 0:
            errors.append(f"Row {number}: the amount must be more than nothing.")
        elif kind in ("EARNING", "EMPLOYER"):
            head = heads.get(account)
            person, office = r.get("functionary", "").upper(), r.get("office", "").upper()
            if person and person not in people:
                errors.append(f"Row {number}: functionary {person} was not found.")
            elif not person and compulsory:
                errors.append(f"Row {number}: give the functionary.")
            elif office and office not in own:
                errors.append(f"Row {number}: office {office} was not found, or offices do not keep accounts yet.")
            elif head is None or head.head_type != "EXPENSE" or not head.is_posting or not head.is_active:
                errors.append(f"Row {number}: {account or '(blank)'} is not an expenditure account.")
            else:
                lines.append({"kind": kind, "function": function, "head_id": head.id, "head": head, "code": None, "advance": None, "amount": amount,
                              "functionary_id": people.get(person), "office_id": own[office].id if office else None})
        elif kind == "DEDUCTION":
            if account in codes:
                lines.append({"kind": kind, "function": function, "head_id": codes[account]["headId"], "code": account, "advance": None,
                              "amount": amount})
            elif account in advances:
                advance = advances[account]
                recovering[advance.id] = recovering.get(advance.id, ZERO) + amount
                free = owed[advance.id]["paid"] - owed[advance.id]["recovered"] - owed[advance.id]["waiting"]
                if recovering[advance.id] > free:
                    errors.append(f"Row {number}: only ₹{max(free, ZERO):,.2f} of advance {account} is still to come back.")
                lines.append({"kind": kind, "function": function, "head_id": advance.head_id, "code": account, "advance": advance,
                              "amount": amount})
            else:
                errors.append(f"Row {number}: {account or '(blank)'} is neither a deduction code nor an advance of this fund.")
        else:
            employee, name = r.get("employeeno", ""), r.get("name", "")
            bank, ifsc = r.get("bankaccount", ""), r.get("ifsc", "").upper()
            if not employee or len(name) < 3 or not re.match(r"^[0-9]{6,30}$", bank) or not re.match(IFSC_PATTERN, ifsc):
                errors.append(f"Row {number}: net pay needs the employee number, name, bank account and IFSC.")
            elif employee in seen:
                errors.append(f"Row {number}: employee {employee} appears twice.")
            else:
                seen.add(employee)
                employees.append({"employee_no": employee[:30], "name": name[:150], "account_number": bank, "ifsc": ifsc,
                                  "function": function, "amount": amount})
    if errors:
        more = f" (and {len(errors) - 10} more)" if len(errors) > 10 else ""
        raise bad_request("Nothing was loaded. " + " ".join(errors[:10]) + more)

    def total(kind):
        return sum((x["amount"] for x in lines if x["kind"] == kind), ZERO)

    earnings, employer, deductions = total("EARNING"), total("EMPLOYER"), total("DEDUCTION")
    net = sum((x["amount"] for x in employees), ZERO)
    if not employees or not earnings:
        raise bad_request("Nothing was loaded. A run needs earnings and the net pay of at least one employee.")
    if earnings + employer != deductions + net:
        raise bad_request(f"Nothing was loaded. Earnings and employer contributions come to ₹{earnings + employer:,.2f}, but deductions "
                          f"and net pay to ₹{deductions + net:,.2f}.")
    return {"fund": fund, "lines": lines, "employees": employees, "earnings": earnings, "employer": employer, "deductions": deductions,
            "net": net, "setup": setup}


def _wanted(fund_id: str, lines) -> Dict:
    """What a run takes from the budget: earnings and employer contributions by account and function."""
    out: Dict = {}
    for x in lines:
        kind, head, function, amount = (x["kind"], x["head_id"], x["function"].id, x["amount"]) if isinstance(x, dict) \
            else (x.kind, x.head_id, x.function_id, x.amount)
        if kind in ("EARNING", "EMPLOYER"):
            key = (fund_id, head, function)
            out[key] = out.get(key, ZERO) + amount
    return out


@router.post("/payroll/check")
async def check_run(payload: PayrollIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The establishment budget check before a run (FIN-FR-015). Nothing is saved."""
    ctx.require("payroll.load")
    run = await read_run(db, ctx, payload)
    mode = await get_setting(db, ctx.tenant_id, "budget.overspend")
    return {"earnings": float(run["earnings"]), "employer": float(run["employer"]), "deductions": float(run["deductions"]),
            "net": float(run["net"]), "employees": len(run["employees"]), "overspend": mode,
            "budget": [] if mode == "OFF" else await shortfalls(db, ctx, _wanted(run["fund"].id, run["lines"]))}


async def load_run(db: AsyncSession, ctx: FinContext, p: PayrollIn) -> FinPayrollRun:
    run = await read_run(db, ctx, p)
    twin = await db.scalar(select(FinPayrollRun.run_no).where(
        FinPayrollRun.tenant_id == ctx.tenant_id, func.lower(FinPayrollRun.reference) == p.reference.lower(),
        FinPayrollRun.status != "CANCELLED").limit(1))
    if twin:
        raise conflict(f"Payroll run {p.reference} is already loaded as {twin}.")
    await enforce(db, ctx, _wanted(run["fund"].id, run["lines"]), p.over_budget_reason, deciding=False)
    row = FinPayrollRun(tenant_id=ctx.tenant_id, run_no=f"PAY/{p.month}/{await next_number(db, ctx.tenant_id, 'payroll'):04d}", month=p.month,
                        reference=p.reference, fund_id=run["fund"].id, earnings=run["earnings"], employer=run["employer"],
                        deductions=run["deductions"], net=run["net"], employees=len(run["employees"]),
                        over_budget_reason=(p.over_budget_reason or "").strip() or None, loaded_by=ctx.username)
    db.add(row)
    await db.flush()
    for number, x in enumerate(run["lines"], start=1):
        line = FinPayrollLine(id=str(uuid.uuid4()), tenant_id=ctx.tenant_id, run_id=row.id, line_no=number, kind=x["kind"], function_id=x["function"].id,
                              head_id=x["head_id"], code=x["code"], advance_id=x["advance"].id if x["advance"] else None, amount=x["amount"])
        db.add(line)
        if x.get("functionary_id") or x.get("office_id"):
            await db.flush()
            db.add(FinPayrollLineCode(tenant_id=ctx.tenant_id, payroll_line_id=line.id, functionary_id=x["functionary_id"], office_id=x["office_id"]))
    for e in run["employees"]:
        db.add(FinPayrollNet(tenant_id=ctx.tenant_id, run_id=row.id, employee_no=e["employee_no"], name=e["name"],
                             account_number=e["account_number"], ifsc=e["ifsc"], function_id=e["function"].id, amount=e["amount"]))
    audit(db, ctx, "PAYROLL_LOADED", "payroll", row.id, None, {"runNo": row.run_no, "net": float(row.net)})
    await db.flush()
    return row


@router.post("/payroll/runs", status_code=201)
async def add_run(payload: PayrollIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.load")
    row = await load_run(db, ctx, payload)
    await db.commit()
    return await detail(db, ctx, row)


async def _run(db: AsyncSession, ctx: FinContext, run_id: str, lock: bool = False) -> FinPayrollRun:
    stmt = select(FinPayrollRun).where(FinPayrollRun.tenant_id == ctx.tenant_id, FinPayrollRun.id == run_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This payroll run was not found.")
    return row


def _row(run: FinPayrollRun, fund: FinFund) -> Dict:
    return {"id": run.id, "runNo": run.run_no, "month": run.month, "reference": run.reference, "fundCode": fund.code,
            "earnings": float(run.earnings), "employer": float(run.employer), "deductions": float(run.deductions), "net": float(run.net),
            "employees": run.employees, "status": run.status, "loadedBy": run.loaded_by, "loadedAt": run.loaded_at, "passedBy": run.passed_by}


@router.get("/payroll/runs")
async def list_runs(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                    limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("payroll.view")
    stmt = select(FinPayrollRun, FinFund).join(FinFund, FinFund.id == FinPayrollRun.fund_id).where(FinPayrollRun.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinPayrollRun.run_no.ilike(like), FinPayrollRun.reference.ilike(like), FinPayrollRun.month.ilike(like)))
    if status:
        stmt = stmt.where(FinPayrollRun.status == status)
    rows, total = await paginate(db, stmt.order_by(FinPayrollRun.month.desc(), FinPayrollRun.run_no.desc()), skip, limit)
    return page([_row(r, f) for r, f in rows], total, skip, limit)


async def _paid(db: AsyncSession, tenant_id: str, kind: str, ids: List[str]) -> Dict[str, Dict]:
    """ref id -> the payment that has it or last had it (the status sent back to Payroll)."""
    out: Dict[str, Dict] = {}
    rows = (await db.execute(select(FinPaymentItem, FinPayment.payment_no).join(FinPayment, FinPayment.id == FinPaymentItem.payment_id)
                             .where(FinPaymentItem.tenant_id == tenant_id, FinPaymentItem.kind == kind, FinPaymentItem.ref_id.in_(ids or [""]))
                             .order_by(FinPayment.prepared_at))).all()
    for item, number in rows:
        if item.status in ("PAID", "PENDING") or item.ref_id not in out:
            out[item.ref_id] = {"status": item.status, "order": number, "utr": item.utr, "paidOn": item.paid_on,
                                "failureReason": item.failure_reason}
    return out


async def _blocker(db: AsyncSession, ctx: FinContext, run: FinPayrollRun) -> Optional[str]:
    if run.status != "SUBMITTED" or not ctx.can("payroll.pass"):
        return None
    if run.loaded_by == ctx.username:
        return "You loaded this run, so someone else must pass it."
    return await limit_blocker(db, ctx, run.earnings + run.employer, "payroll run")


async def _codes(db: AsyncSession, run: FinPayrollRun) -> Dict[str, FinPayrollLineCode]:
    return {c.payroll_line_id: c for c in (await db.execute(select(FinPayrollLineCode).join(
        FinPayrollLine, FinPayrollLine.id == FinPayrollLineCode.payroll_line_id).where(FinPayrollLine.run_id == run.id))).scalars().all()}


async def detail(db: AsyncSession, ctx: FinContext, run: FinPayrollRun) -> Dict:
    fund = await db.scalar(select(FinFund).where(FinFund.id == run.fund_id))
    lines = (await db.execute(select(FinPayrollLine).where(FinPayrollLine.run_id == run.id).order_by(FinPayrollLine.line_no))).scalars().all()
    nets = (await db.execute(select(FinPayrollNet).where(FinPayrollNet.run_id == run.id).order_by(FinPayrollNet.employee_no))).scalars().all()
    dues = (await db.execute(select(FinPayrollDue).where(FinPayrollDue.run_id == run.id).order_by(FinPayrollDue.code))).scalars().all()
    heads = await named(db, FinAccountHead, [x.head_id for x in lines])
    functions = await named(db, FinFunction, [x.function_id for x in lines] + [x.function_id for x in nets])
    salary, deducted = await _paid(db, ctx.tenant_id, "SALARY", [n.id for n in nets]), await _paid(db, ctx.tenant_id, "PAYDED", [d.id for d in dues])
    codes = await _codes(db, run)
    persons = await named(db, FinFunctionary, [c.functionary_id for c in codes.values()])
    own = await named(db, FinOffice, [c.office_id for c in codes.values()])

    def coded(line_id):
        c = codes.get(line_id)
        return {"functionaryName": persons[c.functionary_id].name if c and c.functionary_id else None,
                "officeName": own[c.office_id].name if c and c.office_id else None}

    voucher = (await vouchers_by_id(db, [run.voucher_id])).get(run.voucher_id)
    blocker = await _blocker(db, ctx, run)
    budget = []
    if run.status == "SUBMITTED" and await get_setting(db, ctx.tenant_id, "budget.overspend") != "OFF":
        budget = [b for b in await shortfalls(db, ctx, _wanted(run.fund_id, lines)) if b["short"] > 0]
        if budget and blocker is None and ctx.can("payroll.pass") and not ctx.can("budget.override"):
            blocker = "This run is beyond the establishment budget. Only the commissioner can pass it."
    full = ctx.can("payments.approve") or ctx.can("payments.record")
    return {**_row(run, fund), "overBudgetReason": run.over_budget_reason, "returnReason": run.return_reason, "budget": budget,
            "voucher": voucher_ref(voucher), "blocker": blocker,
            "lines": [{"kind": x.kind, "functionName": functions[x.function_id].name, "accountCode": heads[x.head_id].code,
                       "accountName": heads[x.head_id].name, "code": x.code, "amount": float(x.amount), **coded(x.id)} for x in lines],
            "people": [{"employeeNo": n.employee_no, "name": n.name, "account": n.account_number if full else mask(n.account_number),
                        "ifsc": n.ifsc, "functionName": functions[n.function_id].name, "amount": float(n.amount), "payment": salary.get(n.id)}
                       for n in nets],
            "dues": [{"code": d.code, "name": d.name, "payee": d.payee, "amount": float(d.amount), "payment": deducted.get(d.id)} for d in dues],
            "can": {"pass": run.status == "SUBMITTED" and ctx.can("payroll.pass") and blocker is None,
                    "return": run.status == "SUBMITTED" and (run.loaded_by == ctx.username or ctx.can("payroll.pass"))}}


@router.get("/payroll/runs/{run_id}")
async def get_run(run_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The run with what has been paid to each employee and on each deduction: the confirmation Payroll reads back."""
    ctx.require("payroll.view")
    return await detail(db, ctx, await _run(db, ctx, run_id))


@router.get("/payroll/runs/{run_id}/confirmation")
async def confirmation(run_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The file sent back to Payroll and HR: what was paid to each person and on each deduction, or why it was not."""
    ctx.require("payroll.view")
    run = await _run(db, ctx, run_id)
    if run.status != "PASSED":
        raise conflict("Only a run that is in the books has payments to confirm.")
    d = await detail(db, ctx, run)

    def paid(what, number, name, amount, payment):
        p = payment or {}
        return [what, number, name, f"{amount:.2f}", p.get("status") or "NOT_PAID", p.get("paidOn") or "", p.get("utr") or "", p.get("failureReason") or ""]

    return csv_response(f"payment-confirmation-{run.run_no.replace('/', '-')}.csv", ["type", "number", "name", "amount", "status", "paid on", "bank reference", "reason"],
                        [paid("NET", n["employeeNo"], n["name"], n["amount"], n["payment"]) for n in d["people"]]
                        + [paid("DEDUCTION", x["code"], x["payee"], x["amount"], x["payment"]) for x in d["dues"]],
                        [f"Payment confirmation for payroll {run.reference}, {month_name(run.month)}, as on {today()}"])


async def pass_run(db: AsyncSession, ctx: FinContext, run: FinPayrollRun, remark: Optional[str] = None) -> FinVoucher:
    if run.status != "SUBMITTED":
        raise conflict("This run is not waiting to be passed.")
    blocker = await _blocker(db, ctx, run)
    if blocker:
        raise forbidden(blocker)
    setup = await get_setting(db, ctx.tenant_id, "payroll.setup") or {}
    codes = {d["code"]: d for d in setup.get("deductions", [])}
    lines = (await db.execute(select(FinPayrollLine).where(FinPayrollLine.run_id == run.id).order_by(FinPayrollLine.line_no))).scalars().all()
    nets = (await db.execute(select(FinPayrollNet).where(FinPayrollNet.run_id == run.id))).scalars().all()
    await enforce(db, ctx, _wanted(run.fund_id, lines), run.over_budget_reason, deciding=True)
    given = await _codes(db, run)
    grouped: Dict = {}
    recoveries: Dict[str, Decimal] = {}
    dues: Dict = {}
    for x in lines:
        sign = Decimal(-1) if x.kind == "DEDUCTION" else Decimal(1)
        c = given.get(x.id)
        key = (x.head_id, x.function_id, c.functionary_id if c else None, c.office_id if c else None)
        grouped[key] = grouped.get(key, ZERO) + sign * x.amount
        if x.advance_id:
            held = await advance_amounts(db, ctx.tenant_id, [x.advance_id])
            recoveries[x.advance_id] = recoveries.get(x.advance_id, ZERO) + x.amount
            if recoveries[x.advance_id] > held[x.advance_id]["paid"] - held[x.advance_id]["recovered"] - held[x.advance_id]["waiting"]:
                raise conflict(f"Advance {x.code} has since been recovered elsewhere. Send the run back.")
        elif x.kind == "DEDUCTION" and codes.get(x.code, {}).get("remit"):
            dues[(x.code, x.function_id, x.head_id)] = dues.get((x.code, x.function_id, x.head_id), ZERO) + x.amount
    for n in nets:
        key = (setup["salaryPayableHeadId"], n.function_id, None, None)
        grouped[key] = grouped.get(key, ZERO) - n.amount
    entries = [entry(head, function, debit=max(v, ZERO), credit=max(-v, ZERO), functionary_id=person, office_id=office)
               for (head, function, person, office), v in grouped.items()]
    voucher = await propose(db, ctx, source="PAYROLL", kind="JOURNAL", fund_id=run.fund_id, when=today(), reference=run.reference,
                            narration=f"Payroll {run.run_no} for {month_name(run.month)}: {run.employees} employees", lines=entries, send=False)
    voucher.prepared_by = run.loaded_by  # the passer approves what another person loaded
    await submit_voucher(db, ctx, voucher)
    await post_voucher(db, ctx, voucher, remark)
    for advance_id, amount in recoveries.items():
        db.add(FinAdvanceRecovery(tenant_id=ctx.tenant_id, advance_id=advance_id, voucher_id=voucher.id, amount=amount, created_by=ctx.username))
    for (code, function, head), amount in dues.items():
        db.add(FinPayrollDue(tenant_id=ctx.tenant_id, run_id=run.id, code=code, name=codes[code]["name"], payee=codes[code]["payee"],
                             head_id=head, function_id=function, amount=amount))
    run.status, run.passed_by, run.passed_at, run.voucher_id = "PASSED", ctx.username, utcnow(), voucher.id
    audit(db, ctx, "PAYROLL_PASSED", "payroll", run.id, None, {"voucherNo": voucher.voucher_no})
    await db.flush()
    return voucher


@router.post("/payroll/runs/{run_id}/pass")
async def approve_run(run_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("payroll.pass")
    run = await _run(db, ctx, run_id, lock=True)
    await pass_run(db, ctx, run, payload.remark)
    await db.commit()
    return await detail(db, ctx, run)


@router.post("/payroll/runs/{run_id}/return")
async def return_run(run_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Sends a run back: Payroll corrects it and sends it again."""
    run = await _run(db, ctx, run_id, lock=True)
    if run.status != "SUBMITTED":
        raise conflict("This run is not waiting to be passed.")
    if run.loaded_by != ctx.username:
        ctx.require("payroll.pass")
    run.status, run.return_reason = "CANCELLED", payload.reason
    audit(db, ctx, "PAYROLL_SENT_BACK", "payroll", run.id, None, {"reason": payload.reason})
    await db.commit()
    return await detail(db, ctx, run)


# ------------------------------------------------------------------------------------------------
# Paying salaries and deductions
# ------------------------------------------------------------------------------------------------

def _runs_in_books():
    reversing = select(FinVoucher.reversal_of_id).where(FinVoucher.reversal_of_id.isnot(None), FinVoucher.status.in_(("DRAFT", "SUBMITTED")))
    return (FinPayrollRun.status == "PASSED", FinPayrollRun.voucher_id.notin_(reversing))


async def _salaries_waiting(db, ctx, search, ids, skip, limit):
    stmt = (select(FinPayrollNet, FinPayrollRun, FinFund).join(FinPayrollRun, FinPayrollRun.id == FinPayrollNet.run_id)
            .join(FinFund, FinFund.id == FinPayrollRun.fund_id)
            .where(FinPayrollNet.tenant_id == ctx.tenant_id, *_runs_in_books(), FinPayrollNet.id.notin_(_taken(ctx, "SALARY"))))
    if ids is not None:
        stmt = stmt.where(FinPayrollNet.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinPayrollNet.name.ilike(_like(search)), FinPayrollNet.employee_no.ilike(_like(search)),
                              FinPayrollRun.run_no.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinPayrollRun.run_no, FinPayrollNet.employee_no), skip, limit)
    setup = await get_setting(db, ctx.tenant_id, "payroll.setup") or {}
    return [{"kind": "SALARY", "refId": n.id, "reference": f"{run.run_no} {n.employee_no}", "payee": n.name, "detail": f"Net pay for {month_name(run.month)}",
             "amount": float(n.amount), "date": run.passed_at.date(), "fund": fund, "headId": setup.get("salaryPayableHeadId"),
             "functionId": n.function_id, "vendor": None, "named": True, "account": n.account_number, "ifsc": n.ifsc}
            for n, run, fund in rows], total


async def _payroll_dues_waiting(db, ctx, search, ids, skip, limit):
    stmt = (select(FinPayrollDue, FinPayrollRun, FinFund).join(FinPayrollRun, FinPayrollRun.id == FinPayrollDue.run_id)
            .join(FinFund, FinFund.id == FinPayrollRun.fund_id)
            .where(FinPayrollDue.tenant_id == ctx.tenant_id, *_runs_in_books(), FinPayrollDue.id.notin_(_taken(ctx, "PAYDED"))))
    if ids is not None:
        stmt = stmt.where(FinPayrollDue.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinPayrollDue.name.ilike(_like(search)), FinPayrollDue.payee.ilike(_like(search)), FinPayrollRun.run_no.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinPayrollRun.run_no, FinPayrollDue.code), skip, limit)
    return [{"kind": "PAYDED", "refId": d.id, "reference": f"{d.code} {run.run_no}", "payee": d.payee, "detail": f"{d.name} for {month_name(run.month)}",
             "amount": float(d.amount), "date": run.passed_at.date(), "fund": fund, "headId": d.head_id, "functionId": d.function_id,
             "vendor": None, "named": True, "challan": True} for d, run, fund in rows], total


def _still(model):
    async def check(db, ctx, item) -> Optional[str]:
        run = await db.scalar(select(FinPayrollRun).join(model, model.run_id == FinPayrollRun.id).where(model.id == item.ref_id))
        if run is None or run.status != "PASSED" or await db.scalar(select(FinVoucher.id).where(
                FinVoucher.reversal_of_id == run.voucher_id, FinVoucher.status.in_(("DRAFT", "SUBMITTED"))).limit(1)):
            return f"{item.reference}: the payroll run is being reversed."
        return None
    return check


WAITING["SALARY"], WAITING["PAYDED"] = _salaries_waiting, _payroll_dues_waiting
STILL_PAYABLE["SALARY"], STILL_PAYABLE["PAYDED"] = _still(FinPayrollNet), _still(FinPayrollDue)


async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    run = await db.scalar(select(FinPayrollRun).where(FinPayrollRun.tenant_id == ctx.tenant_id, FinPayrollRun.voucher_id == voucher.id))
    if run is None:
        return None
    for kind, model in (("SALARY", FinPayrollNet), ("PAYDED", FinPayrollDue)):
        if await db.scalar(select(FinPaymentItem.id).where(
                FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == kind, FinPaymentItem.status.in_(("PENDING", "PAID")),
                FinPaymentItem.ref_id.in_(select(model.id).where(model.run_id == run.id))).limit(1)):
            return f"Something from payroll run {run.run_no} is paid or on a payment order. Undo that first."
    return None


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    if not voucher.reversal_of_id:
        return
    original = await db.scalar(select(FinVoucher).where(FinVoucher.id == voucher.reversal_of_id))
    if original is None or original.source_module != "PAYROLL":
        return
    reason = await _reversal_guard(db, ctx, original)
    if reason:
        raise conflict(reason)
    run = await db.scalar(select(FinPayrollRun).where(FinPayrollRun.tenant_id == ctx.tenant_id, FinPayrollRun.voucher_id == original.id))
    if run is not None:
        run.status, run.return_reason = "CANCELLED", f"Reversed by {voucher.voucher_no}"
        audit(db, ctx, "PAYROLL_CANCELLED", "payroll", run.id, None, {"reversedBy": voucher.voucher_no})


REVERSAL_GUARDS.append(_reversal_guard)
POSTED_HOOKS.append(_on_posted)

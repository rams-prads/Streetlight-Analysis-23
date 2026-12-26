"""
Module 4 (FIN) start-up data.

Always: the 30 Finance processes in the module catalogue. In development only: the sample chart of accounts, funds, functions,
the current financial year, finance sign-ins and a few demo vouchers (posted, waiting and draft), so every screen has
something real to show; later phases add module postings, banking, payees, a budget, bills, payments and bank statements. A
production deployment loads its own chart through Setup.
"""
import datetime
import json
import logging
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.ptx_calc import financial_year_start
from app.core.security import hash_password
from app.core.module_kit import today
from app.db.fin_models import (
    FinAccountHead, FinBankAccount, FinCounter, FinDeductionRule, FinFunction, FinFund, FinHeadMap, FinPeriod, FinSetting, FinSourceLink, FinYear,
)
from app.db.fin_office_models import FinFunctionary, FinOffice, FinStaffScheme
from app.db.models import ComponentModel, ModuleModel, User

logger = logging.getLogger("urban-fin")

TENANT = "GWMC"
SEED_ACTOR = "system.seed"
DEMO_PASSWORD = "Finance@123"
SAMPLE_CHART = Path(__file__).parent / "state_packs" / "sample_chart.json"

# SRS v2 section 16 and docs/MODULE_COMPONENTS_CATALOGUE.md: (code, name, kind, screen)
FIN_COMPONENTS = [
    ("FIN-F01", "Chart of accounts", "Workflow", "chart"),
    ("FIN-F02", "Funds, banks and service mapping", "Workflow", "funds"),
    ("FIN-F03", "Vendor and contractor master", "Process", "vendors"),
    ("FIN-F04", "Budget preparation", "Process", "budget"),
    ("FIN-F05", "Budget control, commitment and re-appropriation", "Service", "budget"),
    ("FIN-F06", "Grants management", "Process", "grants"),
    ("FIN-F07", "Auto-journals from module postings", "Service", "postings"),
    ("FIN-F08", "Receipt realisation and confirmation", "Service", "postings"),
    ("FIN-F09", "Deposits", "Process", "deposits"),
    ("FIN-F10", "Cash and collection remittance", "Process", "remittance"),
    ("FIN-F11", "Bills", "Process", "bills"),
    ("FIN-F12", "Statutory deductions and remittances", "Process", "bills"),
    ("FIN-F13", "Payments", "Process", "payments"),
    ("FIN-F14", "Advances and imprest", "Process", "advances"),
    ("FIN-F15", "Payroll accounting", "Process", "payroll"),
    ("FIN-F16", "Fixed assets and depreciation", "Process", "assets"),
    ("FIN-F17", "Borrowings and investments", "Process", "borrowings"),
    ("FIN-F18", "Inventory valuation", "Service", "inventory"),
    ("FIN-F19", "GST set-up and output tax invoicing", "Process", "gst"),
    ("FIN-F20", "GST TDS on supplier payments", "Process", "gst"),
    ("FIN-F21", "GST returns and reconciliation", "Report", "gst"),
    ("FIN-F22", "Bank reconciliation", "Process", "reconciliation"),
    ("FIN-F23", "Month-end close", "Process", "years"),
    ("FIN-F24", "Year-end close", "Process", "years"),
    ("FIN-F25", "Financial statements", "Report", "statements"),
    ("FIN-F26", "Audit and compliance", "Process", "audit"),
    ("FIN-F27", "Publication of accounts and Finance Commission compliance", "Report", "statements"),
    ("FIN-F28", "Credit rating readiness", "Report", "rating"),
    ("FIN-F29", "Municipal bond lifecycle", "Process", "bonds"),
    ("FIN-F30", "Finance dashboards and financial health view", "Report", "home"),
]

FIN_USERS = [
    ("accountant@gwmc.gov.in", "P. Madhavi (Accountant)", "accountant"),
    ("accounts.officer@gwmc.gov.in", "G. Ravinder (Accounts Officer)", "accounts_officer"),
    ("internal.auditor@gwmc.gov.in", "N. Farida (Internal Auditor)", "internal_auditor"),
    ("engineering.dept@gwmc.gov.in", "S. Prakash (Engineering)", "department_officer"),
]
# people who already have a sign-in for other modules and also work in Finance
ALSO_FINANCE = ["cashier@gwmc.gov.in", "commissioner@gwmc.gov.in"]


async def _sync_components(db: AsyncSession) -> None:
    if not await db.scalar(select(ModuleModel.code).where(ModuleModel.code == "FIN")):
        return
    rows = {c.code: c for c in (await db.execute(select(ComponentModel).where(ComponentModel.parent_module_code == "FIN"))).scalars().all()}
    for order, (code, name, kind, screen) in enumerate(FIN_COMPONENTS, start=1):
        row = rows.get(code)
        if row is None:
            db.add(ComponentModel(parent_module_code="FIN", code=code, name=name, description=f"{name} - Granular RBAC process under FIN",
                                  component_type=kind, route_path=f"/modules/fin/{screen}", frontend_permission_key=f"{code}:VIEW",
                                  backend_api_permission_key=f"FIN:{code}:EXECUTE",
                                  supported_actions=["VIEW", "CREATE", "UPDATE", "DELETE", "APPROVE", "EXPORT", "MANAGE"],
                                  dependencies=[], status="Published", display_order=order))
        elif row.name != name:
            row.name, row.component_type, row.route_path, row.display_order = name, kind, f"/modules/fin/{screen}", order
            row.description = f"{name} - Granular RBAC process under FIN"
    await db.commit()


async def _seed_reference(db: AsyncSession) -> bool:
    """Sample chart, funds, functions and the current year. Returns False when the city already has a chart."""
    if await db.scalar(select(FinAccountHead.id).where(FinAccountHead.tenant_id == TENANT).limit(1)):
        return False
    from app.api.v1.fin.common import FinContext, set_setting
    from app.api.v1.fin.masters import create_year_rows
    from app.api.v1.fin.offices import offices_from_zones

    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    for code, name in pack["funds"]:
        db.add(FinFund(tenant_id=TENANT, code=code, name=name))
    for code, name in pack["functions"]:
        db.add(FinFunction(tenant_id=TENANT, code=code, name=name))
    for code, name, head_type, parent, group, kind in pack["heads"]:
        db.add(FinAccountHead(tenant_id=TENANT, code=code, name=name, head_type=head_type, parent_code=parent or None,
                              is_posting=group != "group", kind=kind))
    await create_year_rows(db, TENANT, financial_year_start(today()).year)
    set_setting(db, TENANT, "chart.source", "SAMPLE", SEED_ACTOR, pack["note"])
    # who answers for money, and one office for each zone of the city, from the first day of the demo books
    for code, name in pack["functionaries"]:
        db.add(FinFunctionary(tenant_id=TENANT, code=code, name=name))
    set_setting(db, TENANT, "national.setup", pack["nationalPlatform"], SEED_ACTOR, pack["note"])
    await db.flush()
    await offices_from_zones(db, FinContext(tenant_id=TENANT, user={}, username=SEED_ACTOR, roles={"accounts_officer"}, ip="127.0.0.1"))
    set_setting(db, TENANT, "codes.rules", {"functionary": "OPTIONAL", "ward": "OPTIONAL",
                                            "officesFrom": financial_year_start(today()).isoformat()}, SEED_ACTOR, "Demo: offices keep their own accounts")
    await db.commit()
    return True


async def _seed_users(db: AsyncSession) -> None:
    for username, name, role in FIN_USERS:
        if not await db.scalar(select(User.id).where(User.username == username)):
            db.add(User(tenant_id=TENANT, username=username, email=username, password_hash=hash_password(DEMO_PASSWORD),
                        full_name=name, role=role, assigned_modules="FIN"))
    for username in ALSO_FINANCE:
        user = await db.scalar(select(User).where(User.username == username))
        if user is not None and "FIN" not in (user.assigned_modules or "").split(","):
            user.assigned_modules = ",".join(filter(None, [user.assigned_modules, "FIN"]))
    await db.commit()


async def _seed_vouchers(db: AsyncSession) -> None:
    from app.api.v1.fin.common import FinContext
    from app.api.v1.fin.vouchers import new_voucher, post_voucher, submit_voucher

    def person(username, role):
        return FinContext(tenant_id=TENANT, user={}, username=username, roles={role}, ip="127.0.0.1")

    accountant = person("accountant@gwmc.gov.in", "accountant")
    officer = person("accounts.officer@gwmc.gov.in", "accounts_officer")
    commissioner = person("commissioner@gwmc.gov.in", "commissioner")

    heads = {h.code: h.id for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    funds = {f.code: f.id for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == TENANT))).scalars().all()}
    functions = {f.code: f.id for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == TENANT))).scalars().all()}
    now = today()
    start = financial_year_start(now)

    def day(months_back: int, day_of_month: int = 12) -> datetime.date:
        month = now.year * 12 + now.month - 1 - months_back
        value = datetime.date(month // 12, month % 12 + 1, day_of_month)
        return min(max(value, start), now)

    def lines(function: str, *pairs):
        return [{"account_head_id": heads[code], "function_id": functions[function], "ward_id": None,
                 "debit": Decimal(str(dr)), "credit": Decimal(str(cr)), "narration": None} for code, dr, cr in pairs]

    async def make(preparer, voucher_type, fund, when, narration, rows, approver=None, send=True, reference=None):
        voucher = await new_voucher(db, preparer, voucher_type=voucher_type, fund_id=funds[fund], voucher_date=when, narration=narration,
                                    lines=rows, reference=reference)
        if send:
            await submit_voucher(db, preparer, voucher)
        if approver:
            await post_voucher(db, approver, voucher)
        return voucher

    await make(officer, "OPENING", "GEN", start, "Opening balances of the general fund (demo figures)",
               lines("ACC", ("4501001", 25000, 0), ("4502101", 18450000, 0), ("4502102", 4230000, 0), ("4201001", 5000000, 0),
                     ("4102001", 62000000, 0), ("3501001", 0, 1275000), ("3401002", 0, 840000), ("3601001", 0, 4600000),
                     ("3601002", 0, 1200000), ("3101001", 0, 81790000)),
               approver=commissioner, reference="Audited accounts (demo)")
    for back in (6, 5, 4, 3, 2, 1):
        await make(accountant, "PAYMENT", "GEN", day(back, 3), "Salaries and wages for the month",
                   lines("GAD", ("2101001", 962500, 0), ("4502101", 0, 962500)), approver=commissioner)
        await make(accountant, "PAYMENT", "GEN", day(back, 14), "Electricity charges for water pumping stations",
                   lines("WS", ("2301001", 218640, 0), ("4502101", 0, 218640)), approver=officer)
    await make(accountant, "RECEIPT", "GRT", day(3, 20), "State grant for road works received",
               lines("PWR", ("4504001", 5000000, 0), ("3202001", 0, 5000000)), approver=commissioner, reference="G.O. (demo)")
    await make(accountant, "CONTRA", "GEN", day(1, 18), "Cash drawn for office imprest",
               lines("ACC", ("4501001", 20000, 0), ("4502101", 0, 20000)), approver=officer)
    await make(accountant, "PAYMENT", "GEN", day(0, 1), "Printing of demand notices and receipt books",
               lines("REV", ("2202101", 46800, 0), ("4502101", 0, 46800)), approver=officer)
    await make(accountant, "PAYMENT", "GEN", day(0, 2), "Patch repairs to the Hanamkonda main road",
               lines("PWR", ("2305002", 486500, 0), ("4502101", 0, 486500)), reference="Work order (demo)")
    await make(accountant, "JOURNAL", "GEN", day(0, 2), "Salaries earned and not yet paid",
               lines("GAD", ("2101001", 962500, 0), ("3501101", 0, 962500)))
    await make(accountant, "PAYMENT", "GEN", day(0, 3), "Telephone and internet bills",
               lines("GAD", ("2201201", 12460, 0), ("4502101", 0, 12460)), send=False)

    # the older months are already closed; the last two are still waiting for it
    cutoff = day(2, 1)
    for period in (await db.execute(select(FinPeriod).where(FinPeriod.tenant_id == TENANT, FinPeriod.end_date < cutoff))).scalars().all():
        period.status, period.changed_by, period.change_reason = "CLOSED", officer.username, "Month-end close (demo)"
    await db.commit()


async def _seed_banking_demo(db: AsyncSession, officer, commissioner, funds, functions, heads) -> None:
    """One counted day closing per module waiting for the bank (from receipts already seeded), and one earnest money deposit."""
    from app.api.v1.fin.deposits import receive_deposit
    from app.api.v1.fin.sources import MODULES
    from app.api.v1.fin.vouchers import post_voucher
    from app.core.module_kit import utcnow
    from app.db.fin_models import FinDeposit, FinVoucher
    from app.schemas.fin import DepositIn

    for module in MODULES.values():
        R, D = module.receipt, module.day_close
        sample = await db.scalar(select(R).where(R.tenant_id == TENANT, R.status == "VALID", R.payment_mode == "CASH", R.channel == "COUNTER",
                                                 R.day_close_id.is_(None)).order_by(R.receipt_date.desc()).limit(1))
        if sample is None or await db.scalar(select(D.id).where(D.tenant_id == TENANT, D.collector == sample.collected_by,
                                                                D.close_date == sample.receipt_date)):
            continue
        receipts = (await db.execute(select(R).where(R.tenant_id == TENANT, R.collected_by == sample.collected_by,
                                                     R.receipt_date == sample.receipt_date, R.day_close_id.is_(None),
                                                     R.channel.in_(["COUNTER", "FIELD", "CSC"])))).scalars().all()
        cash = sum((r.amount for r in receipts if r.status != "CANCELLED" and r.payment_mode == "CASH"), Decimal("0"))
        other = sum((r.amount for r in receipts if r.status != "CANCELLED" and r.payment_mode != "CASH"), Decimal("0"))
        close = D(tenant_id=TENANT, collector=sample.collected_by, close_date=sample.receipt_date,
                  receipt_count=sum(1 for r in receipts if r.status != "CANCELLED"), system_cash=cash, system_non_cash=other,
                  declared_cash=cash, received_cash=cash, variance=Decimal("0"), status="VERIFIED", verified_by="cashier@gwmc.gov.in",
                  verified_at=utcnow(), remark="Demo day closing")
        db.add(close)
        await db.flush()
        for r in receipts:
            r.day_close_id = close.id
    await db.commit()

    if not await db.scalar(select(FinDeposit.id).where(FinDeposit.tenant_id == TENANT).limit(1)):
        made = await receive_deposit(DepositIn(
            kind="EARNEST", party_name="Kakatiya Civil Works (demo)", purpose="Earnest money for the Subedari drain tender", amount=Decimal("45000"),
            received_on=today(), fund_id=funds["GEN"].id, function_id=functions["PWR"].id, money_head_id=heads["4502101"].id,
            liability_head_id=heads["3401002"].id, reference="Tender (demo)"), ctx=officer, db=db)
        voucher = await db.scalar(select(FinVoucher).where(FinVoucher.id == made["receiptVoucherId"]))
        await post_voucher(db, commissioner, voucher)
        await db.commit()


async def _seed_money_in(db: AsyncSession) -> None:
    """
    Phase 2 demo: bank accounts, where Property Tax and Water money goes, the module balances brought in as opening balances,
    the links switched on and everything since the books began posted. Runs once, and only for the sample chart.
    """
    from app.api.v1.fin.common import FinContext, get_setting, set_setting
    from app.api.v1.fin.posting import run_postings, set_mapping
    from app.api.v1.fin.sources import MODULES
    from app.api.v1.fin.vouchers import new_voucher, post_voucher, submit_voucher

    if await get_setting(db, TENANT, "posting.beginDate") or await db.scalar(select(FinSourceLink.id).where(FinSourceLink.tenant_id == TENANT).limit(1)):
        return
    if await get_setting(db, TENANT, "chart.source") != "SAMPLE":
        return
    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    # accounts added to the sample chart since this database was first seeded
    for code, name, head_type, parent, group, kind in pack["heads"]:
        if code not in heads:
            heads[code] = FinAccountHead(tenant_id=TENANT, code=code, name=name, head_type=head_type, parent_code=parent or None,
                                         is_posting=group != "group", kind=kind)
            db.add(heads[code])
    await db.flush()
    funds = {f.code: f for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == TENANT))).scalars().all()}
    functions = {f.code: f for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == TENANT))).scalars().all()}
    banks = {}
    for head_code, fund_code, bank, branch, number, ifsc in pack["bankAccounts"]:
        row = FinBankAccount(tenant_id=TENANT, account_head_id=heads[head_code].id, fund_id=funds[fund_code].id, bank_name=bank, branch=branch,
                             account_number=number, ifsc=ifsc)
        db.add(row)
        await db.flush()
        banks[head_code] = row.id

    officer = FinContext(tenant_id=TENANT, user={}, username="accounts.officer@gwmc.gov.in", roles={"accounts_officer"}, ip="127.0.0.1")
    commissioner = FinContext(tenant_id=TENANT, user={}, username="commissioner@gwmc.gov.in", roles={"commissioner"}, ip="127.0.0.1")
    begin = financial_year_start(today())
    # the demo books may already have closed months: opening balances and history are posted first, then they are closed again
    closed = (await db.execute(select(FinPeriod).where(FinPeriod.tenant_id == TENANT, FinPeriod.status == "CLOSED"))).scalars().all()
    for period in closed:
        period.status = "OPEN"
    await db.flush()
    setup = {}
    for code, module in MODULES.items():
        plan = pack["posting"][code]
        for source_code, head_code in plan["heads"].items():
            await set_mapping(db, officer, code, source_code, heads[head_code])
        setup[code] = {"fundId": funds[plan["fund"]].id, "functionId": functions[plan["function"]].id,
                       "remittanceBankId": banks[plan["bankHead"]], "onlineBankId": banks[plan["bankHead"]]}
        # what the module held when the books began: money owed, advances and deposits, balanced against the municipal fund
        held = await module.bucket_balances(db, TENANT, before=begin)
        legs = {}
        for bucket, amount in held.items():
            head = heads[plan["heads"].get(f"BUCKET:{bucket}", plan["heads"]["SUSPENSE"])]
            legs[head.id] = legs.get(head.id, Decimal("0")) + amount
        balance = -sum(legs.values(), Decimal("0"))
        municipal = heads[plan["heads"]["OPENING"]].id
        legs[municipal] = legs.get(municipal, Decimal("0")) + balance
        lines = [{"account_head_id": h, "function_id": functions[plan["function"]].id, "ward_id": None,
                  "debit": a if a > 0 else Decimal("0"), "credit": -a if a < 0 else Decimal("0"), "narration": None} for h, a in legs.items() if a != 0]
        if len(lines) > 1:
            voucher = await new_voucher(db, officer, voucher_type="OPENING", fund_id=funds[plan["fund"]].id, voucher_date=begin,
                                        narration=f"Opening balances brought in from {module.name} (demo)", lines=lines,
                                        source_key=f"OPENING:MODULE:{code}")
            await submit_voucher(db, officer, voucher)
            await post_voucher(db, commissioner, voucher)
        await module.set_link(db, TENANT, True, SEED_ACTOR)
    set_setting(db, TENANT, "posting.beginDate", begin.isoformat(), SEED_ACTOR, "Demo: books and module postings start with the year")
    set_setting(db, TENANT, "posting.modules", setup, SEED_ACTOR, "Demo posting setup")
    await db.flush()
    result = await run_postings(db, officer)
    for period in closed:
        period.status = "CLOSED"
    await db.commit()
    logger.info("Finance demo: %s module entries posted into %s vouchers; problems: %s", result["entries"], result["vouchers"], result["problems"])
    await _seed_banking_demo(db, officer, commissioner, funds, functions, heads)


async def _seed_money_out(db: AsyncSession) -> None:
    """
    Phase 3 demo: deduction rules and pre-audit points (marked sample), payees, an approved budget, orders, advances, bills at
    different stages and payment orders. Runs once, and only for the sample chart.
    """
    from app.api.v1.fin.advances import decide_advance, make_advance
    from app.api.v1.fin.bills import checklist_for, enter_bill, pass_bill, submit_bill
    from app.api.v1.fin.budget import committee_approval, council_approval, make_commitment, put_line, start_budget, submit_budget, year_of
    from app.api.v1.fin.common import FinContext, get_setting, set_setting
    from app.api.v1.fin.payments import approve, make_payment, record_result
    from app.api.v1.fin.vendors import create_vendor, verify_vendor
    from app.core.fin_calc import gstin_check_digit
    from app.schemas.fin import (
        AdvanceIn, BillIn, BudgetCreate, CommitmentIn, PaymentIn, PaymentResultIn, ResolutionIn, VendorIn,
    )

    if await db.scalar(select(FinDeductionRule.id).where(FinDeductionRule.tenant_id == TENANT).limit(1)):
        return
    if await get_setting(db, TENANT, "chart.source") != "SAMPLE" or not await get_setting(db, TENANT, "posting.beginDate"):
        return
    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    for code, name, head_type, parent, group, kind in pack["heads"]:
        if code not in heads:
            heads[code] = FinAccountHead(tenant_id=TENANT, code=code, name=name, head_type=head_type, parent_code=parent or None,
                                         is_posting=group != "group", kind=kind)
            db.add(heads[code])
        elif kind == "ADVANCE_GIVEN" and not heads[code].kind:
            heads[code].kind = kind
        elif code == "3502001":
            heads[code].name = name
    await db.flush()
    funds = {f.code: f.id for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == TENANT))).scalars().all()}
    functions = {f.code: f.id for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == TENANT))).scalars().all()}
    rules = {}
    for code, name, category, section, basis, rate, threshold, types, head in pack["deductions"]:
        rules[code] = FinDeductionRule(tenant_id=TENANT, code=code, name=name, category=category, section=section or None, basis=basis,
                                       rate=Decimal(rate), threshold=Decimal(threshold), bill_types=",".join(types), head_id=heads[head].id)
        db.add(rules[code])
    set_setting(db, TENANT, "bills.creditorHeadId", heads[pack["bills"]["creditorHead"]].id, SEED_ACTOR, pack["deductionNote"])
    set_setting(db, TENANT, "bills.checklist", pack["bills"]["checklist"], SEED_ACTOR, "Demo pre-audit points")
    await db.commit()

    def person(username, role):
        return FinContext(tenant_id=TENANT, user={}, username=username, roles={role}, ip="127.0.0.1")

    accountant = person("accountant@gwmc.gov.in", "accountant")
    officer = person("accounts.officer@gwmc.gov.in", "accounts_officer")
    commissioner = person("commissioner@gwmc.gov.in", "commissioner")
    now = today()
    start = financial_year_start(now)

    def back(days: int) -> datetime.date:
        return max(now - datetime.timedelta(days=days), start)

    def gstin(pan: str) -> str:
        first = f"36{pan}1Z"
        return first + gstin_check_digit(first)

    async def payee(kind, name, pan=None, tds=None, gst=False, registered=False, account=None, verified=True):
        made = await create_vendor(VendorIn(
            kind=kind, name=name, pan=pan, gstin=gstin(pan) if registered else None, address="Warangal (demo)",
            bank_name="Sample Payee Bank" if account else None, account_number=account, ifsc="SAMP0000009" if account else None,
            tds_rule_id=rules[tds].id if tds else None, gst_tds=gst), ctx=accountant, db=db)
        if verified:
            await verify_vendor(made["id"], ctx=officer, db=db)
        return made["id"]

    balaji = await payee("CONTRACTOR", "Sri Balaji Constructions (demo)", "AAHFS1234K", "TDS-194C", True, True, "200000100001")
    stationery = await payee("SUPPLIER", "Warangal Stationery Mart (demo)", "ABCPW4321L", "TDS-194C-IND", False, True, "200000100002")
    advocate = await payee("ADVOCATE", "K. Srinivas, Advocate (demo)", "BKLPK5678M", "TDS-194J", False, False, "200000100003")
    power = await payee("UTILITY", "Northern Power Distribution (demo)", account="200000100004")
    anitha = await payee("EMPLOYEE", "R. Anitha, Office Superintendent (demo)", account="200000100005")
    await payee("SUPPLIER", "Bhadrakali Electricals (demo)", "AACFB8765N", "TDS-194C", False, True, "200000100006", verified=False)

    # this year's budget, approved
    year = await year_of(db, TENANT)
    budget = await start_budget(BudgetCreate(year_id=year.id), ctx=accountant, db=db)
    from app.db.fin_models import FinBudget
    row = await db.scalar(select(FinBudget).where(FinBudget.id == budget["id"]))
    for fund, head, function, amount in pack["budget"]:
        await put_line(db, accountant, row, funds[fund], heads[head], functions[function], amount)
    await db.commit()
    await submit_budget(row.id, ctx=accountant, db=db)
    await committee_approval(row.id, ResolutionIn(reference="Resolution 12 (demo)", date=start), ctx=officer, db=db)
    await council_approval(row.id, ResolutionIn(reference="Resolution 4 (demo)", date=start), ctx=commissioner, db=db)

    async def order(kind, reference, vendor, head, function, amount, description):
        c = await make_commitment(db, accountant, CommitmentIn(
            kind=kind, reference=reference, vendor_id=vendor, fund_id=funds["GEN"], account_head_id=heads[head].id,
            function_id=functions[function], amount=Decimal(amount), order_date=back(40), description=description))
        await db.commit()
        return c.id

    works = await order("WORK_ORDER", "WO/PWR/18 (demo)", balaji, "4103001", "PWR", "4800000", "Subedari storm water drain, 1.2 km")
    supplies = await order("PURCHASE_ORDER", "PO/REV/07 (demo)", stationery, "2202101", "REV", "150000", "Receipt books and demand notice forms")

    async def advance(kind, vendor, head, function, amount, percent, purpose):
        a = await make_advance(db, accountant, AdvanceIn(
            kind=kind, vendor_id=vendor, fund_id=funds["GEN"], function_id=functions[function], head_id=heads[head].id, amount=Decimal(amount),
            recovery_percent=Decimal(percent), purpose=purpose))
        await db.flush()
        await decide_advance(db, commissioner, a.id, True, None)
        await db.commit()
        return a.id

    mobilisation = await advance("MOBILISATION", balaji, "4604001", "PWR", "480000", "20", "Mobilisation advance for the Subedari drain")
    imprest = await advance("IMPREST", anitha, "4601002", "GAD", "25000", "0", "Office imprest for petty expenses")

    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.tenant_id == TENANT, FinBankAccount.fund_id == funds["GEN"]).limit(1))

    async def pay(items, narration, utr=None):
        payment = await make_payment(db, accountant, PaymentIn(bank_account_id=bank.id, mode="E_PAYMENT", narration=narration, items=items))
        if utr:
            await approve(db, officer, payment)
            from app.db.fin_models import FinPaymentItem
            ids = list((await db.execute(select(FinPaymentItem.id).where(FinPaymentItem.payment_id == payment.id))).scalars().all())
            await record_result(db, accountant, payment, PaymentResultIn(item_ids=ids, paid=True, paid_on=now, utr=utr))
        await db.commit()

    await pay([{"kind": "ADVANCE", "ref_id": mobilisation}, {"kind": "ADVANCE", "ref_id": imprest}], "Approved advances", "SAMPUTR000001")

    async def bill(bill_type, vendor, head, function, amount, gst, invoice, narration, *, passer=None, send=True, **more):
        made = await enter_bill(BillIn(
            bill_type=bill_type, vendor_id=vendor, fund_id=funds["GEN"], invoice_no=invoice, invoice_date=back(12), received_date=back(6),
            narration=narration, gst_amount=Decimal(gst),
            lines=[{"account_head_id": heads[head].id, "function_id": functions[function], "amount": Decimal(amount)}], **more),
            ctx=accountant, db=db)
        if send:
            from app.db.fin_models import FinBill
            row = await db.scalar(select(FinBill).where(FinBill.id == made["id"]))
            await submit_bill(db, accountant, row)
            if passer:
                await pass_bill(db, passer, row, await checklist_for(db, TENANT, bill_type))
            await db.commit()
        return made["id"]

    await bill("WORKS", balaji, "4103001", "PWR", "1180000", "180000", "SBC/26/041", "First running bill, Subedari storm water drain",
               passer=commissioner, commitment_id=works, document_ref="MB 14, page 22 (demo)")
    paid = await bill("SUPPLY", stationery, "2202101", "REV", "59000", "9000", "WSM-1182", "Receipt books and demand notice forms",
                      passer=officer, commitment_id=supplies, grn_ref="GRN-0031 (demo)")
    await pay([{"kind": "BILL", "ref_id": paid}], "Stationery supply bill", "SAMPUTR000002")
    await bill("LEGAL", advocate, "2205101", "ACC", "75000", "0", "KS/2026/19", "Fees for appearance in the land acquisition appeal")
    await bill("IMPREST", anitha, "2201001", "GAD", "8450", "0", "IMP-NOV (demo)", "Petty office expenses from the imprest", imprest_id=imprest)
    await bill("ENERGY", power, "2301001", "SL", "214300", "0", "NPD-554120", "Street lighting electricity for the month", send=False)

    from app.db.fin_models import FinBill, FinBillDeduction
    tax = (await db.execute(select(FinBillDeduction.id).where(FinBillDeduction.bill_id == paid, FinBillDeduction.amount > 0,
                                                              FinBillDeduction.category == "INCOME_TAX"))).scalars().all()
    if tax:  # one remittance waiting for approval
        await pay([{"kind": "DEDUCTION", "ref_id": i, "payee_name": "Income Tax Department"} for i in tax], "Income tax deducted at source")
    logger.info("Finance demo: payees, budget, orders, advances, bills and payments seeded.")


async def _seed_closing(db: AsyncSession) -> None:
    """
    Phase 4 demo: where provisions are held, how the cash flow statement is classified, three statements of the general fund's
    bank account (the first two reconciled and approved, the last with items waiting) and one accrual. Runs once, and only for
    the sample chart.
    """
    from app.api.v1.fin.closing import make_accrual
    from app.api.v1.fin.common import FinContext, get_setting, set_setting
    from app.api.v1.fin.reconciliation import _entries, approve_reconciliation, import_statement, prepare_reconciliation
    from app.api.v1.fin.vouchers import post_voucher
    from app.db.fin_models import FinStatement, FinVoucher, FinVoucherLine
    from app.schemas.fin import ReconciliationIn, StatementIn

    if await db.scalar(select(FinStatement.id).where(FinStatement.tenant_id == TENANT).limit(1)):
        return
    if await get_setting(db, TENANT, "chart.source") != "SAMPLE" or not await get_setting(db, TENANT, "posting.beginDate"):
        return
    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    for code, name, head_type, parent, group, kind in pack["heads"]:
        if code not in heads:
            heads[code] = FinAccountHead(tenant_id=TENANT, code=code, name=name, head_type=head_type, parent_code=parent or None,
                                         is_posting=group != "group", kind=kind)
            db.add(heads[code])
    await db.flush()
    closing = pack["closing"]
    now = today()
    start = financial_year_start(now)
    year = f"{start.year}-{str(start.year + 1)[-2:]}"
    set_setting(db, TENANT, "closing.provisionHeadId", heads[closing["provisionHead"]].id, SEED_ACTOR, "Demo closing rules")
    set_setting(db, TENANT, "statements.cashFlow", closing["cashFlow"], SEED_ACTOR, "Demo cash flow classification")
    set_setting(db, TENANT, "statements.notes", {year: closing["notes"]}, SEED_ACTOR, "Demo notes")
    await db.commit()

    def person(username, role):
        return FinContext(tenant_id=TENANT, user={}, username=username, roles={role}, ip="127.0.0.1")

    accountant = person("accountant@gwmc.gov.in", "accountant")
    officer = person("accounts.officer@gwmc.gov.in", "accounts_officer")
    month_start = now.replace(day=1)
    ends = []  # the last day of the three latest complete months of this year
    day = month_start - datetime.timedelta(days=1)
    while day > start and len(ends) < 3:
        ends.insert(0, day)
        day = day.replace(day=1) - datetime.timedelta(days=1)
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.tenant_id == TENANT,
                                                        FinBankAccount.account_head_id == heads["4502101"].id))
    if bank is None or not ends:
        return
    entries = await _entries(db, accountant, bank.account_head_id, FinVoucher.voucher_date <= ends[-1])
    opening = sum((line.debit - line.credit for line in (await db.execute(
        select(FinVoucherLine).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id).where(
            FinVoucherLine.tenant_id == TENANT, FinVoucherLine.account_head_id == bank.account_head_id, FinVoucher.status == "POSTED",
            FinVoucher.voucher_type == "OPENING"))).scalars().all()), Decimal("0"))
    # the last payment of the latest month has not reached the bank yet
    held = next((e["id"] for e in reversed(entries) if e["amount"] < 0 and e["date"] >= ends[-1].replace(day=1)), None)
    bank_side = []
    for e in entries:
        cleared = e["date"] + datetime.timedelta(days=1)
        if e["id"] != held and cleared <= ends[-1]:
            bank_side.append((cleared, ("NEFT " if e["amount"] < 0 else "CR ") + e["narration"][:70], e["reference"] or "", e["amount"]))
    last_month = ends[-1].replace(day=1)
    bank_side.append((last_month.replace(day=20), "BANK CHARGES AND GST", "CHG-DEMO-01", Decimal("-590.00")))
    bank_side.append((ends[-1], "INTEREST CREDITED ON BALANCE", "INT-DEMO-01", Decimal("12345.00")))
    from_day, balance = start, opening
    for number, to_day in enumerate(ends):
        rows = sorted((x for x in bank_side if from_day <= x[0] <= to_day), key=lambda x: x[0])
        closing_balance = balance + sum((x[3] for x in rows), Decimal("0"))
        text = "\n".join(["date,description,reference,withdrawal,deposit"] + [
            f"{d.isoformat()},\"{words.replace(chr(34), chr(39))}\",{ref},{-amount if amount < 0 else ''},{amount if amount > 0 else ''}"
            for d, words, ref, amount in rows])
        await import_statement(db, accountant, StatementIn(
            bank_account_id=bank.id, date_from=from_day, date_to=to_day, opening_balance=balance, closing_balance=closing_balance,
            csv=text if rows else "", file_name=f"demo-statement-{to_day:%Y-%m}.csv"))
        if number < len(ends) - 1:
            row = await prepare_reconciliation(db, accountant, ReconciliationIn(bank_account_id=bank.id, as_of=to_day, note="Demo"))
            await approve_reconciliation(db, officer, row)
        await db.commit()
        from_day, balance = to_day + datetime.timedelta(days=1), closing_balance

    if len(ends) >= 2:  # electricity used in the month before last and billed later: recorded then, undone the next day
        function = await db.scalar(select(FinFunction.id).where(FinFunction.tenant_id == TENANT, FinFunction.code == "WS"))
        fund = await db.scalar(select(FinFund.id).where(FinFund.tenant_id == TENANT, FinFund.code == "GEN"))
        when = ends[-2]
        period = await db.scalar(select(FinPeriod).where(FinPeriod.tenant_id == TENANT, FinPeriod.start_date <= when, FinPeriod.end_date >= when))
        if period is not None and period.status == "OPEN":
            lines = [{"account_head_id": heads[code].id, "function_id": function, "ward_id": None, "debit": Decimal(debit),
                      "credit": Decimal(credit), "narration": None} for code, debit, credit in
                     (("2301001", "218640", "0"), (closing["provisionHead"], "0", "218640"))]
            voucher = await make_accrual(db, accountant, voucher_date=when, fund_id=fund, reference=None, kind="ACCRUAL",
                                         narration=f"Electricity for water pumping in {when:%B}, bill not yet received",
                                         source_key="ACCRUAL:DEMO", lines=lines)
            await post_voucher(db, officer, voucher)
            await db.commit()
    logger.info("Finance demo: bank statements, reconciliations and an accrual seeded.")


async def _seed_statutory(db: AsyncSession) -> None:
    """
    Phase 5 demo: payroll codes and two runs, asset classes with the buildings and road already in the books and a depreciation
    run, a grant part used with a certificate, a loan, an investment, stores stock, GST registration with invoices and input
    credit. Runs once, and only for the sample chart.
    """
    from app.api.v1.fin.assets import add_asset, run_depreciation, save_class
    from app.api.v1.fin.bills import checklist_for, enter_bill, pass_bill, submit_bill
    from app.api.v1.fin.vendors import create_vendor, verify_vendor
    from app.api.v1.fin.common import FinContext, get_setting, set_setting
    from app.api.v1.fin.gst import claim_credit, file_month, raise_invoice, save_service
    from app.api.v1.fin.grants import charge, certificate_figures, make_grant, release
    from app.api.v1.fin.payroll import load_run, pass_run
    from app.api.v1.fin.stock import add_item, load_moves, post_issues
    from app.api.v1.fin.treasury import add_investment, add_loan
    from app.api.v1.fin.vouchers import new_voucher, post_voucher, submit_voucher
    from app.core.fin_calc import gstin_check_digit
    from app.core.module_kit import dumps
    from app.db.fin_models import FinAssetClass, FinBill, FinGrantCertificate, FinVoucher, FinVoucherLine
    from app.schemas.fin import (
        AssetClassIn, AssetIn, BillIn, GrantIn, GrantUseIn, GstServiceIn, InvestmentIn, LoanIn, PayrollIn, ReleaseIn, StockItemIn,
        TaxInvoiceIn, VendorIn,
    )

    if await db.scalar(select(FinAssetClass.id).where(FinAssetClass.tenant_id == TENANT).limit(1)):
        return
    if await get_setting(db, TENANT, "chart.source") != "SAMPLE" or not await get_setting(db, TENANT, "posting.beginDate"):
        return
    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    for code, name, head_type, parent, group, kind in pack["heads"]:
        if code not in heads:
            heads[code] = FinAccountHead(tenant_id=TENANT, code=code, name=name, head_type=head_type, parent_code=parent or None,
                                         is_posting=group != "group", kind=kind)
            db.add(heads[code])
    await db.flush()
    s = pack["statutory"]
    h = {code: row.id for code, row in heads.items()}
    funds = {f.code: f.id for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == TENANT))).scalars().all()}
    functions = {f.code: f.id for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == TENANT))).scalars().all()}
    banks = {b.account_head_id: b.id for b in (await db.execute(select(FinBankAccount).where(FinBankAccount.tenant_id == TENANT))).scalars().all()}

    def person(username, role):
        return FinContext(tenant_id=TENANT, user={}, username=username, roles={role}, ip="127.0.0.1")

    accountant = person("accountant@gwmc.gov.in", "accountant")
    officer = person("accounts.officer@gwmc.gov.in", "accounts_officer")
    commissioner = person("commissioner@gwmc.gov.in", "commissioner")
    now = today()
    start = financial_year_start(now)
    last_end = now.replace(day=1) - datetime.timedelta(days=1)  # the end of last month
    before_end = last_end.replace(day=1) - datetime.timedelta(days=1)
    ago = lambda days: max(now - datetime.timedelta(days=days), start)  # noqa: E731

    async def journal(fund, function, when, narration, rows, approve=True, kind="JOURNAL"):
        voucher = await new_voucher(db, accountant, voucher_type=kind, fund_id=funds[fund], voucher_date=when, narration=narration,
                                    lines=[{"account_head_id": h[c], "function_id": functions[function], "ward_id": None,
                                            "debit": Decimal(dr), "credit": Decimal(cr), "narration": None} for c, dr, cr in rows])
        await submit_voucher(db, accountant, voucher)
        if approve:
            await post_voucher(db, commissioner, voucher)
        return voucher

    async def approve(voucher):
        await post_voucher(db, commissioner, voucher)

    # ---- settings -------------------------------------------------------------------------------------------------------
    set_setting(db, TENANT, "payroll.setup", {
        "salaryPayableHeadId": h[s["payroll"]["payable"]],
        "deductions": [{"code": c, "name": n, "headId": h[a], "payee": payee, "remit": remit} for c, n, a, payee, remit in s["payroll"]["deductions"]]},
        SEED_ACTOR, s["note"])
    set_setting(db, TENANT, "assets.setup", {f"{k}HeadId": h[v] for k, v in s["assetSetup"].items()}, SEED_ACTOR, s["note"])
    set_setting(db, TENANT, "treasury.setup", {"interestPayableHeadId": h[s["treasury"]["payable"]],
                                               "interestReceivableHeadId": h[s["treasury"]["receivable"]]}, SEED_ACTOR, s["note"])
    set_setting(db, TENANT, "stock.setup", {"fundId": funds["GEN"], "functionId": functions["PWR"]}, SEED_ACTOR, s["note"])
    first = f"36{s['gst']['pan']}1Z"
    set_setting(db, TENANT, "gst.setup", {
        "gstin": first + gstin_check_digit(first), "legalName": s["gst"]["legalName"], "eInvoice": False, "cgstHeadId": h[s["gst"]["cgst"]],
        "sgstHeadId": h[s["gst"]["sgst"]], "igstHeadId": h[s["gst"]["igst"]], "receivableHeadId": h[s["gst"]["receivable"]],
        "creditHeadId": h[s["gst"]["credit"]]}, SEED_ACTOR, s["note"])
    cash_flow = pack["closing"]["cashFlow"]
    set_setting(db, TENANT, "statements.cashFlow", cash_flow, SEED_ACTOR, "Demo cash flow classification")
    await db.commit()

    # ---- fixed assets ---------------------------------------------------------------------------------------------------
    classes = {}
    for code, name, asset, accumulated, expense, life, salvage in s["assetClasses"]:
        row = await save_class(db, officer, AssetClassIn(code=code, name=name, asset_head_id=h[asset], accumulated_head_id=h[accumulated],
                                                         expense_head_id=h[expense], life_years=life, salvage_percent=Decimal(salvage)))
        classes[code] = row.id
    for name, cost, where in (("Municipal head office building", "42000000", "Warangal"), ("Hanamkonda zonal office", "20000000", "Hanamkonda")):
        await add_asset(db, accountant, AssetIn(name=f"{name} (demo)", class_id=classes["BUILDING"], fund_id=funds["GEN"],
                                                function_id=functions["GAD"], location=where, acquired_on=datetime.date(2015, 4, 1),
                                                in_use_from=datetime.date(2015, 4, 1), source="OPENING", cost=Decimal(cost)))
    road = await db.scalar(select(FinVoucherLine.id).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id).where(
        FinVoucherLine.tenant_id == TENANT, FinVoucherLine.account_head_id == h["4103001"], FinVoucher.status == "POSTED",
        FinVoucher.fund_id == funds["GEN"], FinVoucherLine.debit > 0, FinVoucher.voucher_type != "OPENING").limit(1))
    if road:
        await add_asset(db, accountant, AssetIn(name="Subedari storm water drain, first reach (demo)", class_id=classes["ROAD"],
                                                fund_id=funds["GEN"], function_id=functions["PWR"], location="Subedari",
                                                external_ref="ENG-PWR-18 (demo)", acquired_on=ago(30), in_use_from=ago(30), source="SPENDING",
                                                voucher_line_ids=[road]))
    await db.commit()
    if before_end > start:
        for voucher in await run_depreciation(db, accountant, before_end.strftime("%Y-%m")):
            await approve(voucher)
        await db.commit()

    # ---- grant ----------------------------------------------------------------------------------------------------------
    grant = await make_grant(db, accountant, GrantIn(
        name="State grant for road works (demo)", source="STATE", nature="CAPITAL", sanction_ref="G.O. 214 (demo)", sanction_date=start,
        amount=Decimal("10000000"), bank_account_id=banks[h["4504001"]], unspent_head_id=h["3202001"], used_head_id=h["3105001"],
        conditions="Spend on roads and drains only. Utilisation certificate within three months of the year end. (Demo conditions.)",
        valid_until=datetime.date(start.year + 1, 3, 31)))
    received = await db.scalar(select(FinVoucher).where(FinVoucher.tenant_id == TENANT, FinVoucher.fund_id == funds["GRT"],
                                                        FinVoucher.voucher_type == "RECEIPT", FinVoucher.status == "POSTED").limit(1))
    await release(db, accountant, grant, ReleaseIn(release_date=received.voucher_date if received else ago(60), amount=Decimal("5000000"),
                                                   reference="First instalment (demo)", already_in_books=True))
    spent = await journal("GRT", "PWR", ago(25), "Cement concrete road, Kazipet main road, first bill (demo)",
                          [("4103001", "1200000", "0"), ("4504001", "0", "1200000")], kind="PAYMENT")
    line = await db.scalar(select(FinVoucherLine.id).where(FinVoucherLine.voucher_id == spent.id, FinVoucherLine.debit > 0))
    await approve(await charge(db, accountant, grant, GrantUseIn(voucher_line_ids=[line], project="Kazipet main road (demo)")))
    figures = await certificate_figures(db, grant, start, now)
    db.add(FinGrantCertificate(tenant_id=TENANT, grant_id=grant.id, number="UC-DEMO-1", date_from=start, date_to=now,
                               snapshot_json=dumps(figures), prepared_by=accountant.username))
    await db.commit()

    # ---- borrowings and investments -------------------------------------------------------------------------------------
    loan = await add_loan(db, accountant, LoanIn(
        lender="State Urban Finance Corporation (demo)", sanction_ref="SUFC/26/17 (demo)", fund_id=funds["GEN"],
        function_id=functions["PWR"], loan_head_id=h["3301001"], interest_head_id=h["2401001"], principal=Decimal("6000000"),
        rate=Decimal("8.5"), drawn_on=now, instalments=24, every_months=3, first_due=now + datetime.timedelta(days=21),
        bank_account_id=banks[h["4502101"]]))
    await approve(await db.scalar(select(FinVoucher).where(FinVoucher.id == loan.voucher_id)))
    await add_investment(db, accountant, InvestmentIn(
        institution="Sample State Bank", reference="FD 00417 (demo)", function_id=functions["ACC"], head_id=h["4201001"],
        income_head_id=h["1710101"], amount=Decimal("5000000"), rate=Decimal("7.1"), invested_on=datetime.date(start.year - 1, 10, 1),
        matures_on=datetime.date(start.year + 1, 3, 31), bank_account_id=banks[h["4502101"]], already_in_books=True))
    await db.commit()

    # ---- stores ---------------------------------------------------------------------------------------------------------
    for code, name, unit, stock, expense in s["stockItems"]:
        await add_item(db, accountant, StockItemIn(code=code, name=f"{name} (demo)", unit=unit, stock_head_id=h[stock], expense_head_id=h[expense]))
    await journal("GEN", "PWR", ago(45), "Stores received on supplier invoices (demo)",
                  [("4301001", "260000", "0"), ("3501001", "0", "260000")])
    d1, d2, d3 = ago(45), max(before_end, ago(45)), max(now - datetime.timedelta(days=2), start)
    await load_moves(db, accountant, "\n".join([
        "date,item,type,quantity,value,reference,function",
        f"{d1},CEMENT,RECEIPT,400,152000,GRN-101,", f"{d1},PIPE110,RECEIPT,600,84000,GRN-102,", f"{d1},BLEACH,RECEIPT,500,24000,GRN-103,",
        f"{d2},CEMENT,ISSUE,150,,ISS-201,PWR", f"{d2},PIPE110,ISSUE,220,,ISS-202,WS", f"{d2},BLEACH,ISSUE,120,,ISS-203,PH",
        f"{d3},CEMENT,ISSUE,60,,ISS-204,PWR"]))
    await approve(await post_issues(db, accountant, d2))
    await db.commit()

    # ---- payroll --------------------------------------------------------------------------------------------------------
    zone = await db.scalar(select(FinOffice.code).where(FinOffice.tenant_id == TENANT, FinOffice.is_head.is_(False)).order_by(FinOffice.code).limit(1))
    coded = await db.scalar(select(FinFunctionary.id).where(FinFunctionary.tenant_id == TENANT, FinFunctionary.code == "ZCO"))
    at_zone = f",,,,,ZCO,{zone}" if zone and coded else ",,,,"  # a city seeded before offices has neither

    def payroll_file(extra=""):
        rows = ["type,function,account,amount,employeeNo,name,bankAccount,ifsc,functionary,office",
                "EARNING,GAD,2101001,124000,,,,", f"EARNING,GAD,2101001,62000{at_zone}", "EARNING,GAD,2102001,24000,,,,", "EMPLOYER,GAD,2102001,18600,,,,",
                "DEDUCTION,GAD,PF,37200,,,,", "DEDUCTION,GAD,PT,600,,,,", "DEDUCTION,GAD,TDS-SAL,9000,,,,", "DEDUCTION,GAD,SOCIETY,3000,,,,",
                "NET,GAD,,78000,E-1001,K. Lakshmi (demo),300000200001,SAMP0000009",
                "NET,GAD,,61800,E-1002,M. Yadagiri (demo),300000200002,SAMP0000009",
                "NET,GAD,,39000,E-1003,S. Rehana (demo),300000200003,SAMP0000009"]
        return "\n".join(rows) + extra

    for offset, month_end, passed in ((1, before_end, True), (2, last_end, False)):
        if month_end <= start:
            continue
        month = month_end.strftime("%Y-%m")
        run = await load_run(db, accountant, PayrollIn(month=month, fund_id=funds["GEN"], reference=f"HR-{month} (demo)", csv=payroll_file()))
        if passed:
            await pass_run(db, commissioner, run)
        await db.commit()

    # ---- GST ------------------------------------------------------------------------------------------------------------
    services = {}
    for code, name, sac, treatment, rate, income in s["gst"]["services"]:
        row = await save_service(db, officer, GstServiceIn(code=code, name=name, sac=sac, treatment=treatment, rate=Decimal(rate),
                                                           income_head_id=h[income], fund_id=funds["GEN"], function_id=functions["REV"]))
        services[code] = row.id

    def gstin(state, pan):
        text = f"{state}{pan}1Z"
        return text + gstin_check_digit(text)

    async def invoice(code, when, name, value, recipient=None, description="", ref=None):
        row = await raise_invoice(db, accountant, TaxInvoiceIn(service_id=services[code], invoice_date=when, recipient_name=name,
                                                               recipient_gstin=recipient, description=description, taxable=Decimal(value),
                                                               module_ref=ref))
        await approve(await db.scalar(select(FinVoucher).where(FinVoucher.id == row.voucher_id)))
        return row

    two_back, one_back = max(before_end, start), max(last_end, start)
    await invoice("RENT", two_back, "Sri Sai Medical Stores (demo)", "45000", gstin("36", "ABCPS4567K"),
                  "Rent of shop 12, municipal complex", "MPM-SHOP-12 (demo)")
    await invoice("RENT", one_back, "Sri Sai Medical Stores (demo)", "45000", gstin("36", "ABCPS4567K"),
                  "Rent of shop 12, municipal complex", "MPM-SHOP-12 (demo)")
    await invoice("ADVT", one_back, "Deccan Outdoor Media (demo)", "80000", gstin("27", "AACCD7788Q"), "Hoarding space, station road",
                  "TPL-HOARD-4 (demo)")
    await invoice("EXEMPT-SERV", one_back, "Resident Welfare Association (demo)", "6000", None, "Special sanitation drive")
    await db.commit()
    if two_back > start:
        await file_month(db, officer, two_back.strftime("%Y-%m"), "AA3600000000001 (demo)")
        await db.commit()
    # upkeep of the rented shops: the one cost here whose GST can be claimed against the tax on rent
    payee = await create_vendor(VendorIn(kind="SUPPLIER", name="Orugallu Facility Services (demo)", pan="AADCO5566F",
                                         gstin=gstin("36", "AADCO5566F"), address="Warangal (demo)", bank_name="Sample Payee Bank",
                                         account_number="200000100007", ifsc="SAMP0000009"), ctx=accountant, db=db)
    await verify_vendor(payee["id"], ctx=officer, db=db)
    made = await enter_bill(BillIn(bill_type="OTHER", vendor_id=payee["id"], fund_id=funds["GEN"], invoice_no="OFS/26/88",
                                   invoice_date=ago(8), received_date=ago(5), narration="Upkeep of the municipal shop complex (demo)",
                                   gst_amount=Decimal("5400"),
                                   lines=[{"account_head_id": h["2305002"], "function_id": functions["PWR"], "amount": Decimal("35400")}]),
                            ctx=accountant, db=db)
    bill = await db.scalar(select(FinBill).where(FinBill.id == made["id"]))
    await submit_bill(db, accountant, bill)
    await pass_bill(db, commissioner, bill, await checklist_for(db, TENANT, "OTHER"))
    await db.commit()
    for voucher in await claim_credit(db, accountant, [bill.id]):
        await approve(voucher)
    await db.commit()
    logger.info("Finance demo: grants, payroll, assets, loans, investments, stock and GST seeded.")


async def _seed_oversight(db: AsyncSession) -> None:
    """
    Phase 6 demo: earlier years' published accounts and a Finance Commission confirmation, an audit sample with queries and a
    statutory objection, a credit rating with the agency's questions, and a green bond with its approvals, spending, escrow pass,
    calendar and incentive claim. Runs once, and only for the sample chart.
    """
    from app.api.v1.fin.assets import add_asset
    from app.api.v1.fin.audit import add_reply, check_item, close_para, make_sample, raise_para
    from app.api.v1.fin.bonds import (
        add_covenant_row, claim_incentive, collected, issue_bond, propose_bond, record_approval, run_escrow, use_proceeds,
    )
    from app.api.v1.fin.common import FinContext, get_setting, set_setting
    from app.api.v1.fin.insights import take_snapshot
    from app.api.v1.fin.national import answer_national, send_national
    from app.api.v1.fin.publication import code_back, current_code, publish, record_elsewhere
    from app.api.v1.fin.rating import add_query, answer_query, open_rating, send_pack
    from app.api.v1.fin.vouchers import new_voucher, post_voucher, submit_voucher
    from app.db.fin_models import FinAssetClass, FinAuditSampleItem, FinBond, FinFcCheck, FinVoucher, FinVoucherLine
    from app.schemas.fin import (
        NationalAnswerIn, NationalIn,
        AssetIn, BondApprovalIn, BondIn, BondIssueIn, BondUseIn, CovenantIn, ExternalPublicationIn, IncentiveIn, ParaCloseIn, ParaIn,
        RatingIn, RatingQueryIn, SampleCheckIn, SampleIn,
    )

    if await db.scalar(select(FinBond.id).where(FinBond.tenant_id == TENANT).limit(1)):
        return
    if await get_setting(db, TENANT, "chart.source") != "SAMPLE" or not await get_setting(db, TENANT, "posting.beginDate"):
        return
    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    o = pack["oversight"]
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    for code, name, head_type, parent, group, kind in pack["heads"]:
        if code not in heads:
            heads[code] = FinAccountHead(tenant_id=TENANT, code=code, name=name, head_type=head_type, parent_code=parent or None,
                                         is_posting=group != "group", kind=kind)
            db.add(heads[code])
    await db.flush()
    h = {code: row.id for code, row in heads.items()}
    funds = {f.code: f.id for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == TENANT))).scalars().all()}
    functions = {f.code: f.id for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == TENANT))).scalars().all()}
    have = {b.account_head_id: b.id for b in (await db.execute(select(FinBankAccount).where(FinBankAccount.tenant_id == TENANT))).scalars().all()}
    for code, number in o["banks"]:
        if h[code] not in have:
            row = FinBankAccount(tenant_id=TENANT, account_head_id=h[code], fund_id=funds["GEN"], bank_name="Sample State Bank",
                                 branch="Bond cell", account_number=number, ifsc="SAMP0000001")
            db.add(row)
            await db.flush()
            have[h[code]] = row.id
    set_setting(db, TENANT, "oversight.setup", o["setup"], SEED_ACTOR, o["note"])

    def person(username, role):
        return FinContext(tenant_id=TENANT, user={}, username=username, roles={role}, ip="127.0.0.1")

    accountant = person("accountant@gwmc.gov.in", "accountant")
    officer = person("accounts.officer@gwmc.gov.in", "accounts_officer")
    commissioner = person("commissioner@gwmc.gov.in", "commissioner")
    auditor = person("internal.auditor@gwmc.gov.in", "internal_auditor")
    now = today()
    start = financial_year_start(now)
    last_end = now.replace(day=1) - datetime.timedelta(days=1)
    ago = lambda days: max(now - datetime.timedelta(days=days), start)  # noqa: E731
    previous, before = code_back(current_code(), 1), code_back(current_code(), 2)

    # ---- published accounts of the years before these books, and a Finance Commission confirmation -------------------
    for code, kind, when, extra in (
            (before, "AUDITED", datetime.date(start.year - 1, 12, 20),
             {"auditor": "State Audit Department (demo)", "opinion": "QUALIFIED", "audited_on": datetime.date(start.year - 1, 11, 30)}),
            (previous, "PROVISIONAL", datetime.date(start.year, 6, 28), {})):
        row = await record_elsewhere(db, officer, ExternalPublicationIn(
            year_code=code, kind=kind, published_on=min(when, now), external_url=f"https://example.org/accounts/{code}-demo", **extra))
        await publish(db, commissioner, row)
        sent = min(when + datetime.timedelta(days=5), now)
        await send_national(db, officer, row, NationalIn(reference=f"NP/{code}/0415 (demo)", submitted_on=sent))
        if kind == "AUDITED":
            await answer_national(db, officer, row, NationalAnswerIn(accepted=True, answered_on=min(sent + datetime.timedelta(days=20), now)))
    db.add(FinFcCheck(tenant_id=TENANT, year_code=current_code(), code="PT_FLOOR", met=True,
                      evidence="Floor rates notified by G.O. 47 (demo)", checked_by=officer.username))
    set_setting(db, TENANT, "oversight.gsdpGrowth", {previous: 11.2}, SEED_ACTOR, "Demo GSDP growth")
    await db.commit()

    # ---- the green bond ---------------------------------------------------------------------------------------------------
    bank = {code: have[h[code]] for code, _ in o["banks"]}
    bond = await propose_bond(db, accountant, BondIn(
        name="Green water and sanitation bond (demo)", purpose="Water treatment and sewerage works under the city's green plan (demo).",
        green=True, amount=Decimal("2500000"), coupon_rate=Decimal("8.2"), tenor_years=10, coupon_months=6,
        redemption_instalments=14, function_id=functions["PWR"], liability_head_id=h[o["bond"]["liability"]],
        interest_head_id=h[o["bond"]["interest"]], proceeds_bank_id=bank["4502201"], escrow_bank_id=bank["4502202"],
        interest_bank_id=bank["4502203"], reserve_bank_id=bank["4502204"], sinking_bank_id=bank["4502205"],
        operating_bank_id=have[h["4502101"]], reserve_required=Decimal("100000"), pledged_modules="PTX", coverage_minimum=Decimal("1.25"),
        trustee="Sample Trustee Services Limited (demo)", merchant_banker="Sample Capital Advisors (demo)", exchange="Sample Exchange (demo)"))
    await record_approval(db, commissioner, bond, BondApprovalIn(kind="COUNCIL", reference="Council resolution 88 (demo)", approved_on=ago(80)))
    await record_approval(db, commissioner, bond, BondApprovalIn(kind="STATE", reference="G.O. 132 (demo)", approved_on=ago(65)))
    voucher = await issue_bond(db, officer, bond, BondIssueIn(issue_date=ago(55), isin="DEMO00000001"))
    await post_voucher(db, commissioner, voucher)
    await db.commit()
    plant = await new_voucher(db, accountant, voucher_type="PAYMENT", fund_id=funds["GEN"], voucher_date=ago(35),
                              narration="Water treatment plant, first running payment from the bond money (demo)",
                              lines=[{"account_head_id": h["4104001"], "function_id": functions["WS"], "ward_id": None,
                                      "debit": Decimal("1500000"), "credit": Decimal("0"), "narration": None},
                                     {"account_head_id": h["4502201"], "function_id": functions["WS"], "ward_id": None,
                                      "debit": Decimal("0"), "credit": Decimal("1500000"), "narration": None}])
    await submit_voucher(db, accountant, plant)
    await post_voucher(db, commissioner, plant)
    line = await db.scalar(select(FinVoucherLine.id).where(FinVoucherLine.voucher_id == plant.id, FinVoucherLine.debit > 0))
    await use_proceeds(db, accountant, bond, BondUseIn(voucher_line_ids=[line], project="Water treatment plant, phase 1 (demo)"))
    plant_class = await db.scalar(select(FinAssetClass.id).where(FinAssetClass.tenant_id == TENANT, FinAssetClass.code == "PLANT"))
    if plant_class:
        await add_asset(db, accountant, AssetIn(name="Water treatment plant, phase 1 (demo)", class_id=plant_class, fund_id=funds["GEN"],
                                                function_id=functions["WS"], location="Warangal", external_ref=bond.bond_no,
                                                acquired_on=plant.voucher_date, in_use_from=plant.voucher_date, source="SPENDING",
                                                voucher_line_ids=[line]))
    await db.commit()
    if last_end >= bond.issue_date and await collected(db, TENANT, bond, bond.issue_date, last_end) > 0:
        done = await run_escrow(db, accountant, bond, last_end)
        await post_voucher(db, commissioner, await db.scalar(select(FinVoucher).where(FinVoucher.id == done.voucher_id)))
        await db.commit()
    for kind, title, to, days, repeat in (
            ("DISCLOSURE", "Half-yearly financial results", "Exchange", 21, 6), ("DISCLOSURE", "Use of proceeds report", "Trustee", -6, 3),
            ("COVENANT", "Debt service reserve kept at the required amount", "Trustee", 40, 3),
            ("DISCLOSURE", "Annual rating surveillance", "Exchange and trustee", 200, 12)):
        await add_covenant_row(db, accountant, bond, CovenantIn(kind=kind, title=f"{title} (demo)", to_whom=to,
                                                                due_on=now + datetime.timedelta(days=days), repeat_months=repeat))
    await claim_incentive(db, officer, bond, IncentiveIn(claimed_on=ago(12), reference="MoHUA claim 14 (demo)"))
    await db.commit()

    # ---- audit ----------------------------------------------------------------------------------------------------------------
    sample = await make_sample(db, auditor, SampleIn(date_from=start, date_to=max(last_end, start), above=Decimal("2000000"), random_count=6))
    items = (await db.execute(select(FinAuditSampleItem).where(FinAuditSampleItem.sample_id == sample.id)
                              .order_by(FinAuditSampleItem.why.desc(), FinAuditSampleItem.voucher_id))).scalars().all()
    for item in items[:2]:
        await check_item(db, auditor, item, SampleCheckIn(in_order=True, remark="Papers on file (demo)"))
    if len(items) > 2:
        await check_item(db, auditor, items[2], SampleCheckIn(in_order=False, title="Supporting papers not on file (demo)",
                                                              remark="The sanction note is not attached to the voucher file (demo)."))
    await db.commit()
    road = await db.scalar(select(FinVoucher).where(FinVoucher.tenant_id == TENANT, FinVoucher.fund_id == funds["GRT"],
                                                    FinVoucher.voucher_type == "PAYMENT", FinVoucher.status == "POSTED").limit(1))
    await raise_para(db, officer, ParaIn(
        source="STATUTORY", audit_year=previous, reference="Para 4.2", title="Measurement book not produced for road work (demo)",
        details="The measurement book supporting the running bill of the road work was not produced to audit (demo).",
        category="RECORDS", amount=Decimal("1200000"), raised_on=ago(40), reply_due=now - datetime.timedelta(days=10),
        assigned_to="engineering.dept@gwmc.gov.in", voucher_numbers=road.voucher_no if road else None))
    closed = await raise_para(db, auditor, ParaIn(
        source="INTERNAL", audit_year=current_code(), title="Penalty for late supply not deducted (demo)",
        details="The supply was late by nineteen days and the penalty in the order was not deducted (demo).", category="LOSS",
        amount=Decimal("18500"), raised_on=ago(35), reply_due=ago(20), assigned_to=accountant.username))
    await add_reply(db, accountant, closed, "The penalty was recovered from the supplier's next bill (demo).")
    await close_para(db, auditor, closed, ParaCloseIn(text="Recovery verified in the ledger (demo).", recovered=Decimal("18500")))
    waiting = await raise_para(db, auditor, ParaIn(
        source="INTERNAL", audit_year=current_code(), title="Cash held overnight above the limit (demo)",
        details="Counter cash on two days was held overnight above the permitted limit (demo).", category="PROCEDURE",
        amount=Decimal("0"), raised_on=ago(18), reply_due=now + datetime.timedelta(days=12), assigned_to=accountant.username))
    await add_reply(db, accountant, waiting, "Bank pick-up is now arranged on the same afternoon (demo).")
    await db.commit()

    # ---- credit rating ---------------------------------------------------------------------------------------------------------
    first = await open_rating(db, officer, RatingIn(agency="Sample Ratings Private Limited (demo)", kind="INITIAL", requested_on=ago(120)))
    await send_pack(db, officer, first)
    first.status, first.rating, first.outlook, first.rated_on = "RATED", "A (demo)", "Stable", ago(90)
    first.pack_sent_on = ago(110)
    first.review_due = ago(90) + datetime.timedelta(days=365)
    review = await open_rating(db, officer, RatingIn(agency="Sample Ratings Private Limited (demo)", kind="SURVEILLANCE", requested_on=ago(20)))
    await send_pack(db, officer, review)
    review.pack_sent_on = ago(18)
    asked = await add_query(db, officer, review, RatingQueryIn(asked_on=ago(12), question="Why did water collections fall behind billing? (demo)",
                                                               due_on=ago(5)))
    await answer_query(db, officer, asked, "New connections were billed in the period and their first dues fall later (demo).")
    await add_query(db, officer, review, RatingQueryIn(asked_on=ago(6), question="Give the debt service reserve position after the bond issue. (demo)",
                                                       due_on=now + datetime.timedelta(days=8)))
    await db.commit()
    await take_snapshot(db, officer)
    await db.commit()
    logger.info("Finance demo: published accounts, audit, rating and bond seeded.")


async def _seed_ahead(db: AsyncSession) -> None:
    """Demo: money in the general fund is free to use for the home page graph; grant, water and bond money is not."""
    from app.api.v1.fin.common import set_setting

    if await db.scalar(select(FinSetting.id).where(FinSetting.tenant_id == TENANT, FinSetting.key == "ahead.setup").limit(1)):
        return
    general = await db.scalar(select(FinFund.id).where(FinFund.tenant_id == TENANT, FinFund.code == "GEN"))
    if general:
        set_setting(db, TENANT, "ahead.setup", {"freeFundIds": [general], "safetyLine": None, "payWithinDays": 7}, SEED_ACTOR,
                    "Demo: the general fund is free to use")
        await db.commit()


async def _seed_staff_dues(db: AsyncSession) -> None:
    """Demo: pension and leave each with a liability valued at the end of last month, one claim ready to pay and one to approve."""
    from app.api.v1.fin.common import FinContext, get_setting
    from app.api.v1.fin.liabilities import approve_claim, make_claim, save_scheme, value_scheme
    from app.api.v1.fin.vouchers import post_voucher
    from app.db.fin_models import FinVoucher
    from app.schemas.fin import StaffClaimIn, StaffSchemeIn, StaffValuationIn

    if await db.scalar(select(FinStaffScheme.id).where(FinStaffScheme.tenant_id == TENANT).limit(1)):
        return
    if await get_setting(db, TENANT, "chart.source") != "SAMPLE" or not await db.scalar(
            select(FinFunctionary.id).where(FinFunctionary.tenant_id == TENANT).limit(1)):
        return
    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    heads = {h.code: h.id for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    fund = await db.scalar(select(FinFund.id).where(FinFund.tenant_id == TENANT, FinFund.code == "GEN"))
    function = await db.scalar(select(FinFunction.id).where(FinFunction.tenant_id == TENANT, FinFunction.code == "GAD"))

    def person(username, role):
        return FinContext(tenant_id=TENANT, user={}, username=username, roles={role}, ip="127.0.0.1")

    accountant, officer = person("accountant@gwmc.gov.in", "accountant"), person("accounts.officer@gwmc.gov.in", "accounts_officer")
    commissioner = person("commissioner@gwmc.gov.in", "commissioner")
    schemes = {code: await save_scheme(db, officer, StaffSchemeIn(code=code, name=name, liability_head_id=heads[liability], expense_head_id=heads[expense]))
               for code, name, liability, expense in pack["staffSchemes"]}
    as_on = max(today().replace(day=1) - datetime.timedelta(days=1), financial_year_start(today()))
    for code, amount, basis, reference in (("PENSION", "4850000", "ACTUARY", "Valuation report 7 (demo)"), ("LEAVE", "1260000", "PAYROLL", "Leave register (demo)")):
        row = await value_scheme(db, accountant, StaffValuationIn(scheme_id=schemes[code].id, fund_id=fund, function_id=function, as_on=as_on,
                                                                  amount=Decimal(amount), basis=basis, reference=reference))
        await post_voucher(db, commissioner, await db.scalar(select(FinVoucher).where(FinVoucher.id == row.voucher_id)))
    for number, (code, employee, name, reason, amount) in enumerate((
            ("LEAVE", "E-0412", "B. Narsaiah (demo)", "Retired from service, 240 days of leave encashed", "386400"),
            ("PENSION", "E-0377", "T. Sarojini (demo)", "Gratuity on retirement", "742000")), start=1):
        claim = await make_claim(db, accountant, StaffClaimIn(
            scheme_id=schemes[code].id, fund_id=fund, function_id=function, employee_no=employee, name=name, reason=reason,
            order_ref=f"HR order {number}/{today().year} (demo)", amount=Decimal(amount), account_number=f"30000020010{number}", ifsc="SAMP0000009"))
        if number == 1:
            await approve_claim(db, commissioner, claim)
    await db.commit()


async def seed_fin_data(db: AsyncSession) -> None:
    await _sync_components(db)
    if settings.ENVIRONMENT != "development":
        return
    created = await _seed_reference(db)
    await _seed_users(db)
    if created:
        if await db.scalar(select(FinYear.id).where(FinYear.tenant_id == TENANT)) and not await db.scalar(
                select(FinCounter.value).where(FinCounter.tenant_id == TENANT, FinCounter.name == "draft")):
            await _seed_vouchers(db)
        logger.info("Finance sample chart, sign-ins and demo vouchers seeded (development only).")
    await _seed_money_in(db)
    await _seed_money_out(db)
    await _seed_closing(db)
    await _seed_statutory(db)
    await _seed_oversight(db)
    await _seed_ahead(db)
    await _seed_staff_dues(db)


async def seed_module_posting(db: AsyncSession, code: str) -> bool:
    """
    Demo: maps a module that began posting after the sample books were seeded (Trade Licences) the way the money-in seed mapped
    Property Tax and Water: its accounts from the sample chart, its fund, function and bank, and its link switched on. Once only,
    and only for the sample chart.
    """
    from app.api.v1.fin.common import FinContext, get_setting, set_setting
    from app.api.v1.fin.posting import set_mapping
    from app.api.v1.fin.sources import MODULES

    if code not in MODULES or await get_setting(db, TENANT, "chart.source") != "SAMPLE" or not await get_setting(db, TENANT, "posting.beginDate"):
        return False
    pack = json.loads(SAMPLE_CHART.read_text(encoding="utf-8"))
    plan = pack["posting"].get(code)
    if plan is None:
        return False
    mapped = set((await db.execute(select(FinHeadMap.source_code).where(FinHeadMap.tenant_id == TENANT, FinHeadMap.module == code))).scalars().all())
    if mapped:
        # mapped already: only the module's codes added since, such as a new waiver account, are mapped now
        missing = {c: h for c, h in plan["heads"].items() if c not in mapped}
        if missing:
            from app.api.v1.fin.common import FinContext as _Ctx
            heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
            # a head the sample chart gained since, such as the penalty for trading without a licence
            for head_code, name, head_type, parent, group, kind in pack["heads"]:
                if head_code in missing.values() and head_code not in heads and parent in heads:
                    heads[head_code] = FinAccountHead(tenant_id=TENANT, code=head_code, name=name, head_type=head_type, parent_code=parent or None,
                                                      is_posting=group != "group", kind=kind)
                    db.add(heads[head_code])
            await db.flush()
            officer = _Ctx(tenant_id=TENANT, user={}, username="accounts.officer@gwmc.gov.in", roles={"accounts_officer"}, ip="127.0.0.1")
            for source_code, head_code in missing.items():
                if head_code in heads:
                    await set_mapping(db, officer, code, source_code, heads[head_code])
            await db.commit()
        return False
    heads = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == TENANT))).scalars().all()}
    for head_code, name, head_type, parent, group, kind in pack["heads"]:
        if head_code not in heads:
            heads[head_code] = FinAccountHead(tenant_id=TENANT, code=head_code, name=name, head_type=head_type, parent_code=parent or None,
                                              is_posting=group != "group", kind=kind)
            db.add(heads[head_code])
    await db.flush()
    funds = {f.code: f for f in (await db.execute(select(FinFund).where(FinFund.tenant_id == TENANT))).scalars().all()}
    functions = {f.code: f for f in (await db.execute(select(FinFunction).where(FinFunction.tenant_id == TENANT))).scalars().all()}
    bank = await db.scalar(select(FinBankAccount.id).where(FinBankAccount.tenant_id == TENANT, FinBankAccount.account_head_id == heads[plan["bankHead"]].id))
    if plan["fund"] not in funds or plan["function"] not in functions or bank is None:
        return False
    officer = FinContext(tenant_id=TENANT, user={}, username="accounts.officer@gwmc.gov.in", roles={"accounts_officer"}, ip="127.0.0.1")
    for source_code, head_code in plan["heads"].items():
        await set_mapping(db, officer, code, source_code, heads[head_code])
    setup = dict(await get_setting(db, TENANT, "posting.modules") or {})
    setup[code] = {"fundId": funds[plan["fund"]].id, "functionId": functions[plan["function"]].id, "remittanceBankId": bank, "onlineBankId": bank}
    set_setting(db, TENANT, "posting.modules", setup, SEED_ACTOR, f"Demo posting setup for {MODULES[code].name}")
    await MODULES[code].set_link(db, TENANT, True, SEED_ACTOR)
    await db.commit()
    logger.info("Finance now posts %s money (demo mapping).", MODULES[code].name)
    return True

"""
Module 4 (FIN) start-up data.

Always: the 30 Finance processes in the module catalogue. In development only: the sample chart of accounts, funds, functions,
the current financial year, finance sign-ins and a few demo vouchers (posted, waiting and draft), so every screen has
something real to show. A production deployment loads its own chart through Setup.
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
from app.db.fin_models import FinAccountHead, FinBankAccount, FinCounter, FinFunction, FinFund, FinPeriod, FinSourceLink, FinYear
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
    from app.api.v1.fin.common import set_setting
    from app.api.v1.fin.masters import create_year_rows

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
                     ("4102001", 62000000, 0), ("3501001", 0, 1275000), ("3401002", 0, 840000), ("3101001", 0, 87590000)),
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

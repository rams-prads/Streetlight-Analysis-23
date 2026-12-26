"""
Shared plumbing for the Finance & Accounting API (Module 4): request context, permissions, settings, number series and audit.
Finance records belong to the city, which is the data tenant (X-Tenant-ID), as in Property Tax and Water.
"""
import copy
import csv
import io
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import dumps, forbidden, loads, today
from app.core.permission_overrides import get_overrides
from app.db.fin_models import FinAuditLog, FinCounter, FinSetting
from app.db.session import get_read_db

ADMIN = {"super_admin", "system_admin"}
COMMISSIONER = {"commissioner"}
ACCOUNTANT = {"accountant"}
ACCOUNTS_OFFICER = {"accounts_officer"}
AUDITOR = {"internal_auditor"}
CASHIER = {"cashier"}
# a department that sends its own bills to the accounts section
DEPARTMENT = {"department_officer"}
BOOKKEEPERS = ACCOUNTANT | ACCOUNTS_OFFICER | AUDITOR | COMMISSIONER
STAFF = ADMIN | BOOKKEEPERS | CASHIER

PERMISSIONS: Dict[str, Set[str]] = {
    "masters.view": STAFF | DEPARTMENT,
    "masters.manage": ACCOUNTS_OFFICER,
    "period.close": ACCOUNTS_OFFICER,
    "period.reopen": COMMISSIONER,
    "voucher.view": BOOKKEEPERS,
    "voucher.prepare": ACCOUNTANT | ACCOUNTS_OFFICER,
    # whoever approves, it is never the person who prepared the voucher (enforced in vouchers.py, even for an administrator)
    "voucher.approve": ACCOUNTS_OFFICER | COMMISSIONER,
    "opening.load": ACCOUNTS_OFFICER,
    "books.view": BOOKKEEPERS,
    "cashbook.view": BOOKKEEPERS | CASHIER,
    "postings.view": BOOKKEEPERS,
    "postings.run": ACCOUNTS_OFFICER | ACCOUNTANT,
    "postings.setup": ACCOUNTS_OFFICER,
    "bankaccounts.manage": ACCOUNTS_OFFICER,
    "banking.view": BOOKKEEPERS | CASHIER,
    "banking.prepare": CASHIER | ACCOUNTANT,
    # the person who prepared a bank deposit never confirms it (enforced in banking.py)
    "banking.confirm": ACCOUNTS_OFFICER | COMMISSIONER,
    "deposits.view": BOOKKEEPERS | CASHIER,
    "deposits.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "vendors.view": STAFF | DEPARTMENT,
    "vendors.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    # whoever entered a payee's details never verifies them (enforced in vendors.py)
    "vendors.verify": ACCOUNTS_OFFICER | COMMISSIONER,
    "budget.view": BOOKKEEPERS | DEPARTMENT,
    "budget.prepare": ACCOUNTANT | ACCOUNTS_OFFICER,
    "budget.approve": ACCOUNTS_OFFICER | COMMISSIONER,
    "budget.override": COMMISSIONER,
    "commitments.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "bills.view": BOOKKEEPERS | CASHIER | DEPARTMENT,
    "bills.viewAll": BOOKKEEPERS | CASHIER,
    "bills.prepare": ACCOUNTANT | ACCOUNTS_OFFICER | DEPARTMENT,
    "bills.pass": ACCOUNTS_OFFICER | COMMISSIONER,
    "bills.setup": ACCOUNTS_OFFICER,
    "advances.view": BOOKKEEPERS | CASHIER,
    "advances.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "advances.approve": ACCOUNTS_OFFICER | COMMISSIONER,
    "payments.view": BOOKKEEPERS | CASHIER,
    "payments.prepare": ACCOUNTANT | ACCOUNTS_OFFICER,
    # whoever prepared a payment never approves it (enforced in payments.py)
    "payments.approve": ACCOUNTS_OFFICER | COMMISSIONER,
    "payments.record": ACCOUNTANT | ACCOUNTS_OFFICER,
    "reconcile.view": BOOKKEEPERS | CASHIER,
    "reconcile.prepare": ACCOUNTANT | ACCOUNTS_OFFICER,
    # whoever prepared a reconciliation never approves it (enforced in reconciliation.py)
    "reconcile.approve": ACCOUNTS_OFFICER | COMMISSIONER,
    "close.view": BOOKKEEPERS,
    "yearclose.prepare": ACCOUNTS_OFFICER,
    "yearclose.approve": COMMISSIONER,
    "statements.view": BOOKKEEPERS,
    "statements.manage": ACCOUNTS_OFFICER,
    "grants.view": BOOKKEEPERS,
    "grants.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    # whoever prepared a utilisation certificate never approves it (enforced in grants.py)
    "grants.certify": ACCOUNTS_OFFICER | COMMISSIONER,
    "payroll.view": BOOKKEEPERS,
    "payroll.load": ACCOUNTANT | ACCOUNTS_OFFICER,
    "payroll.pass": ACCOUNTS_OFFICER | COMMISSIONER,
    "payroll.setup": ACCOUNTS_OFFICER,
    "assets.view": BOOKKEEPERS,
    "assets.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "assets.setup": ACCOUNTS_OFFICER,
    "treasury.view": BOOKKEEPERS,
    "treasury.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "stock.view": BOOKKEEPERS,
    "stock.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "gst.view": BOOKKEEPERS,
    "gst.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "gst.setup": ACCOUNTS_OFFICER,
    "gst.file": ACCOUNTS_OFFICER,
    "audit.view": BOOKKEEPERS | DEPARTMENT,
    # without this a department sees only the queries addressed to it
    "audit.viewAll": BOOKKEEPERS,
    "audit.sample": AUDITOR,
    "audit.record": AUDITOR | ACCOUNTS_OFFICER,
    "audit.reply": ACCOUNTANT | ACCOUNTS_OFFICER | DEPARTMENT,
    # whoever answered a query never closes it (enforced in audit.py)
    "audit.close": AUDITOR,
    "publication.view": BOOKKEEPERS,
    "publication.prepare": ACCOUNTS_OFFICER,
    # whoever prepared the accounts never publishes them (enforced in publication.py)
    "publication.publish": COMMISSIONER,
    "rating.view": BOOKKEEPERS,
    "rating.manage": ACCOUNTS_OFFICER | COMMISSIONER,
    "bonds.view": BOOKKEEPERS,
    "bonds.manage": ACCOUNTANT | ACCOUNTS_OFFICER,
    "bonds.approve": ACCOUNTS_OFFICER | COMMISSIONER,
    "insights.view": BOOKKEEPERS,
    "insights.setup": ACCOUNTS_OFFICER,
    "settings.manage": ADMIN,
}

DEFAULT_SETTINGS: Dict[str, Any] = {
    # highest voucher total each role may approve; null means no limit
    "approval.limits": {"accounts_officer": 1000000, "commissioner": None},
    # NONE until a chart is loaded, then SAMPLE (the demo chart) or OFFICIAL (the city's own)
    "chart.source": "NONE",
    # module entries from this date reach the books; earlier ones come in with the opening balances
    "posting.beginDate": None,
    # per module: {"fundId", "functionId", "remittanceBankId", "onlineBankId"}
    "posting.modules": {},
    # codes on a voucher line beyond account and function: functionary OFF, OPTIONAL or REQUIRED; ward OPTIONAL or REQUIRED;
    # and the date from which offices keep their own accounts (null: one set of accounts for the city)
    "codes.rules": {"functionary": "OPTIONAL", "ward": "OPTIONAL", "officesFrom": None},
    # the city's code on the national platform, and account codes (or their first digits) that go under another national heading
    "national.setup": {"cityCode": "", "map": {}},
    # what happens when a bill or order needs more than the budget has left: BLOCK, ESCALATE (the commissioner may allow) or OFF
    "budget.overspend": "BLOCK",
    # the account that holds what is owed on passed bills
    "bills.creditorHeadId": None,
    # pre-audit points to confirm, by bill type; "ALL" applies to every bill
    "bills.checklist": {},
    # how many days apart a bank line and a book entry of the same amount may be and still match by themselves
    "banking.matchDays": 3,
    # true: a month cannot be closed until every bank account that moved has an approved reconciliation
    "closing.requireReconciliation": False,
    # month and day up to which bills of the year just ended are still expected (state rule)
    "closing.billCutoff": "04-30",
    # the account that holds provisions made for bills at the year end
    "closing.provisionHeadId": None,
    # account or group codes for the cash flow statement; everything else on the balance sheet is operating
    "statements.cashFlow": {"investing": [], "financing": [], "nonCash": []},
    # notes printed under the statements, by year code
    "statements.notes": {},
    # salary payable account and the deductions Payroll may send: [{"code", "name", "headId", "payee", "remit"}]
    "payroll.setup": {},
    # accounts used by the asset register: work in progress, revaluation reserve, gain and loss on disposal
    "assets.setup": {},
    # accounts that hold interest accrued at a period end
    "treasury.setup": {},
    # the home page graph: funds whose money is free to use, the balance to warn below (null: one month of usual costs),
    # and how many days after approval a payment without a due date is expected to leave
    "ahead.setup": {"freeFundIds": [], "safetyLine": None, "payWithinDays": 7},
    # the fund and function stock issues are charged in
    "stock.setup": {},
    # the city's GST registration and the accounts the tax moves through
    "gst.setup": {},
    # account or group codes: income that is not the city's own, interest, and depreciation
    "oversight.setup": {"nonOwnIncome": [], "interest": [], "depreciation": []},
    # the financial health indicators: each is scored 0 at the floor and 100 at the target (a lower target means less is better)
    "oversight.health": [
        {"code": "OWN_SOURCE", "label": "Own revenue as a share of income", "unit": "PERCENT", "weight": 15, "floor": 20, "target": 60},
        {"code": "COLLECTION", "label": "Collection of property tax and water charges", "unit": "PERCENT", "weight": 20, "floor": 40, "target": 90},
        {"code": "OPERATING", "label": "Running expenditure as a share of income", "unit": "PERCENT", "weight": 15, "floor": 120, "target": 80},
        {"code": "DSCR", "label": "Debt service cover", "unit": "TIMES", "weight": 15, "floor": 1, "target": 2},
        {"code": "LIQUIDITY", "label": "Months of spending held in cash and bank", "unit": "MONTHS", "weight": 10, "floor": 1, "target": 6},
        {"code": "BILLS", "label": "Unpaid bills older than 90 days", "unit": "PERCENT", "weight": 10, "floor": 50, "target": 0},
        {"code": "BUDGET", "label": "Spending against the budget to date", "unit": "PERCENT", "weight": 5, "floor": 30, "target": 90},
        {"code": "ACCOUNTS", "label": "Accounts published on time", "unit": "PERCENT", "weight": 10, "floor": 0, "target": 100},
    ],
    # Finance Commission conditions for a grant year; `back` is how many years before it the condition looks at
    "oversight.fcConditions": [
        {"code": "PROVISIONAL", "title": "Provisional accounts of the previous year published online", "rule": "PROVISIONAL", "back": 1},
        {"code": "AUDITED", "title": "Audited accounts of the year before that published online", "rule": "AUDITED", "back": 2},
        {"code": "NATIONAL", "title": "Previous year's accounts submitted to the national platform", "rule": "NATIONAL", "back": 1},
        {"code": "PT_GROWTH", "title": "Property tax collections grew at least as fast as the state's GSDP", "rule": "PT_GROWTH", "back": 1},
        {"code": "PT_FLOOR", "title": "Property tax floor rates are notified", "rule": "MANUAL", "back": 0},
    ],
    # state GSDP growth in per cent, by year code
    "oversight.gsdpGrowth": {},
    # incentive on a municipal bond as a percentage of the issue
    "oversight.bondIncentive": {"NORMAL": 13, "GREEN": 10},
}


def permission_catalog() -> Dict[str, Set[str]]:
    return {key: roles | ADMIN for key, roles in PERMISSIONS.items()}


def role_catalog() -> Set[str]:
    return ADMIN | set().union(*PERMISSIONS.values())


@dataclass
class FinContext:
    tenant_id: str
    user: Dict[str, Any]
    username: str
    roles: Set[str]
    ip: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def can(self, permission: str) -> bool:
        if self.roles & ADMIN:
            return True
        overrides = self.extra.get("overrides", {}).get(permission, {})
        defaults = PERMISSIONS.get(permission, set())
        for role in self.roles:
            if role in overrides:
                if overrides[role]:
                    return True
            elif role in defaults:
                return True
        return False

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise forbidden(f"Your role does not allow this action ({permission}). Ask the accounts section administrator for access.")


async def fin_context(request: Request, tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user),
                      db: AsyncSession = Depends(get_read_db)) -> FinContext:
    roles = set(user.get("realm_access", {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    username = user.get("preferred_username") or user.get("email") or user.get("sub") or "unknown"
    ctx = FinContext(tenant_id=tenant_id, user=user, username=username, roles=roles, ip=request.client.host if request.client else None)
    ctx.extra["overrides"] = await get_overrides(db, tenant_id, "FIN")
    return ctx


async def get_setting(db: AsyncSession, tenant_id: str, key: str) -> Any:
    row = await db.scalar(select(FinSetting).where(FinSetting.tenant_id == tenant_id, FinSetting.key == key,
                                                   FinSetting.effective_from <= today())
                          .order_by(FinSetting.effective_from.desc(), FinSetting.created_at.desc()).limit(1))
    if row is not None:
        return loads(row.value_json)
    return copy.deepcopy(DEFAULT_SETTINGS[key])


def set_setting(db: AsyncSession, tenant_id: str, key: str, value: Any, actor: str, reason: str) -> None:
    db.add(FinSetting(tenant_id=tenant_id, key=key, value_json=dumps(value), effective_from=today(), reason=reason, created_by=actor))


async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.scalar(select(FinCounter).where(FinCounter.tenant_id == tenant_id, FinCounter.name == name).with_for_update())
    if row is None:
        row = FinCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
        await db.flush()
    row.value = (row.value or 0) + 1
    await db.flush()
    return row.value


def audit(db: AsyncSession, ctx: FinContext, action: str, entity_type: str, entity_id: Optional[str], old: Any = None, new: Any = None) -> None:
    db.add(FinAuditLog(tenant_id=ctx.tenant_id, actor=ctx.username, ip_address=ctx.ip, action=action, entity_type=entity_type,
                       entity_id=entity_id, old_json=None if old is None else dumps(old), new_json=None if new is None else dumps(new)))


def _cell(value: Any) -> Any:
    # a spreadsheet would run text that starts like a formula
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t"):
        return "'" + value
    return value


def csv_response(filename: str, header: Sequence[str], rows: Iterable[Sequence[Any]], notes: Optional[List[str]] = None) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)
    for note in notes or []:
        writer.writerow([_cell(note)])
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(v) for v in row])
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def read_csv(text: str, required: Sequence[str]) -> List[Dict[str, str]]:
    """Rows of an uploaded CSV keyed by lower-case column name. Raises ValueError naming what is missing."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    names = [(n or "").strip().lower() for n in (reader.fieldnames or [])]
    missing = [c for c in required if c.lower() not in names]
    if missing:
        raise ValueError(f"The file needs these columns in its first line: {', '.join(required)}. Missing: {', '.join(missing)}.")
    rows = []
    for raw in reader:
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k is not None}
        if any(row.values()):
            rows.append(row)
    if not rows:
        raise ValueError("The file has a heading line but no rows.")
    return rows

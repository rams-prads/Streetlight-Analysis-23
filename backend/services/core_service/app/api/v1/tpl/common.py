"""
What every Town Planning route shares: who may do what, the city's settings, numbers, history, messages and the money ledger.

Everything that can be owed is a pair (ref_type, ref_no), and here ref_type is always CASE: an application or an enforcement case.
"""
import datetime
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from fastapi import Depends, Request
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import BUSINESS_UTC_OFFSET, bad_request, dumps, forbidden, today, utcnow
from app.core.permission_overrides import get_overrides
from app.core.tpl_calc import ZERO, gst_on, money, split_payment
from app.db.models import User, Ward
from app.db.session import get_read_db
from app.db.tpl_models import TplAuditLog, TplCounter, TplEvent, TplMessage, TplSetting
from app.db.tpl_money_models import TplLedger

from .settings import DEFAULT_SETTINGS

ADMIN = {"super_admin", "system_admin", "tenant_admin"}
PLANNER, COMMISSIONER, CASHIER, INSPECTOR = {"town_planner"}, {"commissioner"}, {"cashier"}, {"building_inspector"}
CITIZEN = {"citizen"}
OFFICE = PLANNER | COMMISSIONER

PERMISSIONS: Dict[str, Set[str]] = {
    # the plan, the rules and what they say about a plot
    "check.use": OFFICE | INSPECTOR | CASHIER | CITIZEN,
    "plans.view": OFFICE | INSPECTOR,
    "plans.manage": PLANNER,
    "plans.approve": COMMISSIONER,
    "rules.propose": PLANNER,
    "rules.approve": COMMISSIONER,
    "areas.manage": PLANNER,
    # applications and cases
    "cases.view": OFFICE | INSPECTOR,
    "cases.open": PLANNER,
    "cases.work": PLANNER,
    "cases.approve": COMMISSIONER,
    "enforce.open": PLANNER | INSPECTOR,
    "visits.plan": PLANNER,
    "visits.do": PLANNER | INSPECTOR,
    # land, roads, rights, advertisements and addresses
    "roads.manage": PLANNER,
    "roads.approve": COMMISSIONER,
    "tdr.view": OFFICE | CASHIER,
    "tdr.manage": PLANNER,
    "tdr.approve": COMMISSIONER,
    "sites.manage": PLANNER,
    "streets.manage": PLANNER,
    "streets.approve": COMMISSIONER,
    # money
    "money.view": OFFICE | CASHIER,
    "payment.collect": CASHIER,
    "payment.return": CASHIER,
    "dayclose.submit": CASHIER,
    "dayclose.verify": PLANNER,
    "adjust.ask": PLANNER | CASHIER,
    "adjust.approve": COMMISSIONER,
    # oversight, the map and settings
    "home.view": OFFICE | INSPECTOR,
    "report.view": OFFICE,
    "map.view": OFFICE | INSPECTOR,
    "activity.view": OFFICE,
    "settings.view": OFFICE,
    "settings.manage": COMMISSIONER,
    # an owner's, developer's or agency's own pages
    "portal.use": CITIZEN,
}


def permission_catalog() -> Dict[str, Set[str]]:
    return {key: roles | ADMIN for key, roles in PERMISSIONS.items()}


def role_catalog() -> Set[str]:
    return ADMIN | set().union(*PERMISSIONS.values())

@dataclass
class TplContext:
    tenant_id: str
    user: Dict[str, Any]
    username: str
    roles: Set[str]
    ip: Optional[str] = None
    ward_ids: Optional[Set[str]] = None  # None: the whole city; field staff with a ward see only that ward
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

    def require(self, *permissions: str) -> None:
        """Any one of these is enough."""
        if not any(self.can(p) for p in permissions):
            raise forbidden(f"Your role does not allow this action ({permissions[0]}). Ask the town planning section's administrator for access.")

    def in_scope(self, column):
        return true() if self.ward_ids is None else column.in_(self.ward_ids or {""})

    def ensure_scope(self, ward_id: Optional[str]) -> None:
        if self.ward_ids is not None and ward_id not in self.ward_ids:
            raise forbidden("This is outside your ward.")

    @property
    def is_citizen(self) -> bool:
        return self.can("portal.use") and not self.can("cases.view") and not self.can("money.view") and not self.roles & ADMIN


FIELD_ROLES = INSPECTOR


async def tpl_context(request: Request, tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user), db: AsyncSession = Depends(get_read_db)) -> TplContext:
    roles = set(user.get("realm_access", {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    username = user.get("preferred_username") or user.get("email") or user.get("sub") or "unknown"
    ctx = TplContext(tenant_id=tenant_id, user=user, username=username, roles=roles, ip=request.client.host if request.client else None)
    ctx.extra["overrides"] = await get_overrides(db, tenant_id, "TPL")
    if roles and roles <= FIELD_ROLES:
        assigned = await db.scalar(select(User.assigned_ward).where(User.username == username))
        numbers = [int(n) for n in re.findall(r"\d+", assigned or "")]
        if numbers:
            ctx.ward_ids = set((await db.execute(select(Ward.id).where(Ward.tenant_id == tenant_id, Ward.ward_number.in_(numbers)))).scalars().all())
    return ctx


def system_context(tenant_id: str, actor: str = "system") -> TplContext:
    return TplContext(tenant_id=tenant_id, user={}, username=actor, roles={"super_admin"})


# ------------------------------------------------------------------------------------------------
# Settings: everything a council decides is data with the date it applies from
# ------------------------------------------------------------------------------------------------

async def get_setting(db: AsyncSession, tenant_id: str, key: str, as_of: Optional[datetime.date] = None) -> Any:
    """The value in force on `as_of` (default today); the shipped default when the city has not set one."""
    row = await db.scalar(select(TplSetting).where(TplSetting.tenant_id == tenant_id, TplSetting.key == key, TplSetting.effective_from <= (as_of or today()))
                          .order_by(TplSetting.effective_from.desc(), TplSetting.created_at.desc()).limit(1))
    if row is not None:
        return json.loads(row.value_json)
    if key not in DEFAULT_SETTINGS:
        raise KeyError(key)
    return json.loads(json.dumps(DEFAULT_SETTINGS[key]))


def named(rows: Sequence[Dict], code: str) -> Optional[Dict]:
    return next((r for r in rows if r["code"] == code), None)


# ------------------------------------------------------------------------------------------------
# Numbers, history, audit and messages
# ------------------------------------------------------------------------------------------------

async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.scalar(select(TplCounter).where(TplCounter.tenant_id == tenant_id, TplCounter.name == name).with_for_update())
    if row is None:
        row = TplCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
        await db.flush()
    row.value = (row.value or 0) + 1
    await db.flush()
    return row.value


async def take_numbers(db: AsyncSession, tenant_id: str, name: str, count: int) -> int:
    """Takes `count` numbers at once and returns the first, for long runs."""
    first = await next_number(db, tenant_id, name)
    if count > 1:
        row = await db.scalar(select(TplCounter).where(TplCounter.tenant_id == tenant_id, TplCounter.name == name).with_for_update())
        row.value += count - 1
        await db.flush()
    return first


async def new_doc_no(db: AsyncSession, tenant_id: str, prefix: str, counter: str) -> str:
    return f"{prefix}-{tenant_id}-{today():%Y%m}-{await next_number(db, tenant_id, counter):06d}"


def audit(db: AsyncSession, ctx: TplContext, action: str, entity_type: str, entity_id: Optional[str], old: Any = None, new: Any = None) -> None:
    db.add(TplAuditLog(tenant_id=ctx.tenant_id, actor=ctx.username, ip_address=ctx.ip, action=action, entity_type=entity_type, entity_id=entity_id,
                       old_json=None if old is None else dumps(old), new_json=None if new is None else dumps(new)))


def note(db: AsyncSession, ctx: TplContext, ref_type: str, ref_no: str, text: str, public: bool = True, te: Optional[str] = None) -> None:
    """One line in a record's history. `te`: the same in Telugu, for lines the person it belongs to may read."""
    db.add(TplEvent(tenant_id=ctx.tenant_id, ref_type=ref_type, ref_no=ref_no, text=text, text_te=te, is_public=public, actor=ctx.username))


async def history(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str, public: bool = False) -> List[Dict]:
    stmt = select(TplEvent).where(TplEvent.tenant_id == tenant_id, TplEvent.ref_type == ref_type, TplEvent.ref_no == ref_no)
    if public:
        stmt = stmt.where(TplEvent.is_public.is_(True))
    rows = (await db.execute(stmt.order_by(TplEvent.at.desc(), TplEvent.id))).scalars().all()
    return [{"text": e.text, "textTe": e.text_te or e.text, "at": e.at, **({} if public else {"actor": e.actor})} for e in rows]


async def tell(db: AsyncSession, tenant_id: str, mobile: Optional[str], template: str, en: str, te: str, *, ref: Tuple[str, str], once: Optional[str] = None, first: bool = False) -> bool:
    """An SMS through the stand-in sender. False when the same message has gone already. `first`: it cannot have (its number was made just now), so a long run need not look."""
    if once and not first and await db.scalar(select(TplMessage.id).where(TplMessage.tenant_id == tenant_id, TplMessage.dedupe_key == once)):
        return False
    db.add(TplMessage(tenant_id=tenant_id, recipient=mobile, template=template, message_en=en, message_te=te, ref_type=ref[0], ref_no=ref[1], dedupe_key=once,
                      status="LOGGED_STAND_IN" if mobile else "NO_RECIPIENT"))
    return True


def local_now() -> datetime.datetime:
    """The city's clock, without a zone: visits and drives are planned in it."""
    return utcnow() + BUSINESS_UTC_OFFSET


def day_text(day: datetime.date) -> str:
    return f"{day.day} {day:%b %Y}"


def day_te(day: datetime.date) -> str:
    """A date in Telugu messages, written in figures."""
    return f"{day:%d-%m-%Y}"


def when_text(moment: datetime.datetime) -> str:
    clock = f"{moment:%I:%M %p}".lstrip("0").lower()
    return f"{day_text(moment.date())}, {clock}"


def span_text(starts: datetime.datetime, ends: datetime.datetime) -> str:
    """From when to when, with the day said once when both are on it."""
    return f"{when_text(starts)} to {when_text(ends).split(', ', 1)[1] if starts.date() == ends.date() else when_text(ends)}"


def mask_mobile(mobile: Optional[str]) -> Optional[str]:
    return f"{'X' * 6}{mobile[-4:]}" if mobile and len(mobile) >= 4 else None


async def wards_of(db: AsyncSession, tenant_id: str) -> Dict[str, Ward]:
    return {w.id: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == tenant_id).order_by(Ward.ward_number))).scalars().all()}


def ward_number(wards: Dict[str, Ward], ward_id: Optional[str]) -> Optional[int]:
    w = wards.get(ward_id or "")
    return w.ward_number if w else None


async def ward_here(db: AsyncSession, tenant_id: str, lat: float, lng: float) -> Optional[str]:
    """The ward a place on the map is in."""
    from app.api.v1.grv.common import ward_at
    return (await ward_at(db, tenant_id, lat, lng))[0]


async def ward_or_refuse(db: AsyncSession, ctx: TplContext, ward_id: str) -> Ward:
    w = await db.scalar(select(Ward).where(Ward.id == ward_id, Ward.tenant_id == ctx.tenant_id))
    if w is None:
        raise bad_request("Choose a ward of this city.")
    return w


# ------------------------------------------------------------------------------------------------
# The ledger
# ------------------------------------------------------------------------------------------------

@dataclass
class Ref:
    """What an entry is about."""
    type: str
    no: str
    ward_id: Optional[str] = None
    name: str = ""
    mobile: Optional[str] = None
    label: str = ""  # "Layout TLP-..." for messages and the counter


async def heads_of(db: AsyncSession, ctx: TplContext) -> Dict[str, str]:
    if "heads" not in ctx.extra:
        ctx.extra["heads"] = await get_setting(db, ctx.tenant_id, "accountHeads")
    return ctx.extra["heads"]


async def post(db: AsyncSession, ctx: TplContext, ref: Ref, txn_type: str, component: str, bucket: str, amount: Any, *, on: Optional[datetime.date] = None,
               narration: str = "", reference: Optional[str] = None, mode: Optional[str] = None, receipt_id: Optional[str] = None, reversal_of: Optional[TplLedger] = None) -> None:
    amount = money(amount)
    if amount == 0:
        return
    db.add(TplLedger(tenant_id=ctx.tenant_id, ref_type=ref.type, ref_no=ref.no, ward_id=ref.ward_id, entry_date=on or today(), txn_type=txn_type, component=component,
                     bucket=bucket, account_head=(await heads_of(db, ctx)).get(component) or "AH-TPL-UNMAPPED", amount=amount, payment_mode=mode, reference_no=reference or ref.no,
                     receipt_id=receipt_id, is_reversal=reversal_of is not None, reversal_of_id=reversal_of.id if reversal_of else None, narration=narration or None, created_by=ctx.username))


async def balances(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str) -> Dict[str, Decimal]:
    await db.flush()
    rows = (await db.execute(select(TplLedger.bucket, func.sum(TplLedger.amount)).where(TplLedger.tenant_id == tenant_id, TplLedger.ref_type == ref_type, TplLedger.ref_no == ref_no)
                             .group_by(TplLedger.bucket))).all()
    return {b: money(v) for b, v in rows}


def owed(bal: Dict[str, Decimal]) -> Decimal:
    """What is to be paid; a deposit held is not money towards it, an advance is."""
    return money(sum((v for b, v in bal.items() if b != "DEPOSIT"), ZERO))


async def owed_by(db: AsyncSession, tenant_id: str, ref_type: str, numbers: Sequence[str]) -> Dict[str, Decimal]:
    """number -> what is owed, for a list on screen."""
    if not numbers:
        return {}
    rows = (await db.execute(select(TplLedger.ref_no, func.sum(TplLedger.amount)).where(TplLedger.tenant_id == tenant_id, TplLedger.ref_type == ref_type, TplLedger.ref_no.in_(list(numbers)),
                                                                                         TplLedger.bucket != "DEPOSIT").group_by(TplLedger.ref_no))).all()
    return {no: money(v) for no, v in rows}


async def charge_once(db: AsyncSession, ctx: TplContext, ref: Ref, component: str, amount: Any, *, gst: Any = 0, deposit: Any = 0, text: str = "", txn: str = "FEE") -> None:
    """A one-time charge, its tax and its deposit, each on its own account."""
    await post(db, ctx, ref, txn, component, "FEE", amount, narration=text)
    await post(db, ctx, ref, "FEE", "GST", "FEE", gst, narration=f"GST: {text}")
    await post(db, ctx, ref, "FEE", "DEPOSIT", "FEE", deposit, narration=f"Refundable deposit: {text}")


async def take_off(db: AsyncSession, ctx: TplContext, ref: Ref, amount: Any, component: str, txn: str, text: str) -> Decimal:
    """Lowers what is owed by up to `amount`, newest bucket last, and returns what was taken off."""
    bal = await balances(db, ctx.tenant_id, ref.type, ref.no)
    done = ZERO
    for bucket, part in split_payment(money(amount), bal).items():
        if bucket != "ADVANCE":
            await post(db, ctx, ref, txn, component, bucket, -part, narration=text)
            done += part
    return done


async def tax_for(db: AsyncSession, ctx: TplContext, kind: str, amount: Any) -> Tuple[Decimal, Decimal]:
    return gst_on((await get_setting(db, ctx.tenant_id, "gst")).get(kind) or {}, amount)

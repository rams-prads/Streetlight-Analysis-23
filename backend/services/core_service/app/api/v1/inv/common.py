"""What every Stores route shares: who may do what, the city's settings, numbers, history, papers and the names shown beside codes."""
import datetime
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from fastapi import Depends, Request
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_tenant, get_current_user
from app.core.module_kit import bad_request, dumps, forbidden, loads, not_found, today, utcnow  # noqa: F401
from app.core.permission_overrides import get_overrides
from app.db.inv_models import InvAuditLog, InvBin, InvCounter, InvEvent, InvItem, InvMessage, InvPaper, InvSetting, InvStore
from app.db.models import User, Ward
from app.db.session import get_read_db

from .settings import DEFAULT_SETTINGS

ADMIN = {"super_admin", "system_admin", "tenant_admin"}
STORES, KEEPER, COMMISSIONER = {"stores_officer"}, {"storekeeper"}, {"commissioner"}
ACCOUNTS, TRANSPORT = {"accountant", "accounts_officer"}, {"transport_officer"}
# departments that use material: their officers decide for their own staff
HEADS = {"water_officer", "department_officer", "sanitary_inspector"}
CREWS = {"water_field_staff", "sanitation_staff"}
OFFICE = STORES | COMMISSIONER | ACCOUNTS

PERMISSIONS: Dict[str, Set[str]] = {
    # what there is, and where
    "items.view": OFFICE | KEEPER | HEADS | CREWS | TRANSPORT,
    "items.manage": STORES,
    "stores.manage": STORES,
    "stock.view": OFFICE | KEEPER | HEADS,
    "value.view": OFFICE,
    "opening.load": STORES,
    # asking and giving
    "request.ask": STORES | KEEPER | HEADS | CREWS | TRANSPORT,
    "request.view": OFFICE | KEEPER,
    "request.approve": STORES | HEADS | COMMISSIONER,
    "stock.give": STORES | KEEPER,
    "stock.move": STORES | KEEPER,
    "correct.ask": STORES | KEEPER,
    "correct.approve": STORES | COMMISSIONER,
    # buying
    "buy.view": OFFICE,
    "buy.manage": STORES,
    "buy.approve": STORES | COMMISSIONER,
    "goods.receive": STORES | KEEPER,
    "goods.inspect": STORES | HEADS,
    # looking after it
    "fuel.view": OFFICE | TRANSPORT | KEEPER,
    "fuel.fill": STORES | KEEPER | TRANSPORT,
    "fuel.manage": STORES | TRANSPORT,
    "workers.view": OFFICE | KEEPER | HEADS,
    "workers.manage": STORES,
    "gear.manage": STORES | KEEPER,
    "tools.manage": STORES | KEEPER,
    "count.plan": STORES,
    "count.do": STORES | KEEPER | ACCOUNTS,
    "disposal.view": OFFICE,
    "disposal.propose": STORES,
    "disposal.decide": COMMISSIONER,
    # oversight
    "home.view": OFFICE | KEEPER,
    "report.view": OFFICE,
    "activity.view": STORES | COMMISSIONER,
    "settings.view": STORES | COMMISSIONER,
    "settings.manage": COMMISSIONER,
}


def permission_catalog() -> Dict[str, Set[str]]:
    return {key: roles | ADMIN for key, roles in PERMISSIONS.items()}


def role_catalog() -> Set[str]:
    return ADMIN | set().union(*PERMISSIONS.values())


@dataclass
class InvContext:
    tenant_id: str
    user: Dict[str, Any]
    username: str
    roles: Set[str]
    ip: Optional[str] = None
    store_ids: Optional[Set[str]] = None  # None: every store; a storekeeper works in their own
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
            raise forbidden(f"Your role does not allow this action ({permissions[0]}). Ask the stores section's administrator for access.")

    def in_stores(self, column):
        return true() if self.store_ids is None else column.in_(self.store_ids or {""})

    def ensure_store(self, store_id: Optional[str]) -> None:
        if self.store_ids is not None and store_id not in self.store_ids:
            raise forbidden("This is not one of your stores.")

    def not_own(self, username: Optional[str], what: str) -> None:
        """Nobody decides on their own work, an administrator included."""
        if username and username == self.username:
            raise forbidden(f"You {what}, so someone else has to decide.")


async def _stores_kept(db: AsyncSession, tenant_id: str, username: str) -> Set[str]:
    rows = (await db.execute(select(InvStore.id, InvStore.keepers_json).where(InvStore.tenant_id == tenant_id))).all()
    return {sid for sid, keepers in rows if username in loads(keepers, [])}


async def inv_context(request: Request, tenant_id: str = Depends(get_current_tenant), user: Dict = Depends(get_current_user), db: AsyncSession = Depends(get_read_db)) -> InvContext:
    roles = set(user.get("realm_access", {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    username = user.get("preferred_username") or user.get("email") or user.get("sub") or "unknown"
    ctx = InvContext(tenant_id=tenant_id, user=user, username=username, roles=roles, ip=request.client.host if request.client else None)
    ctx.extra["overrides"] = await get_overrides(db, tenant_id, "INV")
    if roles and roles <= KEEPER:
        ctx.store_ids = await _stores_kept(db, tenant_id, username)
    return ctx


def system_context(tenant_id: str, actor: str = "system") -> InvContext:
    return InvContext(tenant_id=tenant_id, user={}, username=actor, roles={"super_admin"})


async def get_setting(db: AsyncSession, tenant_id: str, key: str, as_of: Optional[datetime.date] = None) -> Any:
    """The value in force on `as_of` (default today); the shipped default when the city has not set one."""
    row = await db.scalar(select(InvSetting).where(InvSetting.tenant_id == tenant_id, InvSetting.key == key, InvSetting.effective_from <= (as_of or today()))
                          .order_by(InvSetting.effective_from.desc(), InvSetting.created_at.desc()).limit(1))
    return json.loads(row.value_json) if row is not None else json.loads(json.dumps(DEFAULT_SETTINGS[key]))


async def linked(db: AsyncSession, tenant_id: str, code: str) -> bool:
    return bool(((await get_setting(db, tenant_id, "integrationLinks")).get(code) or {}).get("enabled"))


def named(rows: Sequence[Dict], code: Optional[str]) -> Optional[Dict]:
    return next((r for r in rows if r["code"] == code), None)


async def departments(db: AsyncSession, ctx: InvContext) -> List[Dict]:
    if "departments" not in ctx.extra:
        ctx.extra["departments"] = await get_setting(db, ctx.tenant_id, "departments")
    return ctx.extra["departments"]


async def my_departments(db: AsyncSession, ctx: InvContext, deciding: bool = False) -> List[str]:
    """The departments this person belongs to; `deciding`: only those they approve for."""
    return [d["code"] for d in await departments(db, ctx) if ctx.roles & set(d["officers"] + ([] if deciding else d["staff"]))]


# ------------------------------------------------------------------------------------------------
# Numbers, history, papers and messages
# ------------------------------------------------------------------------------------------------

async def next_number(db: AsyncSession, tenant_id: str, name: str) -> int:
    row = await db.scalar(select(InvCounter).where(InvCounter.tenant_id == tenant_id, InvCounter.name == name).with_for_update().execution_options(populate_existing=True))
    if row is None:
        row = InvCounter(tenant_id=tenant_id, name=name, value=0)
        db.add(row)
        await db.flush()
    row.value = (row.value or 0) + 1
    await db.flush()
    return row.value


async def new_doc_no(db: AsyncSession, tenant_id: str, prefix: str) -> str:
    return f"{prefix}-{today():%y%m}-{await next_number(db, tenant_id, prefix):05d}"


def audit(db: AsyncSession, ctx: InvContext, action: str, entity_type: str, entity_id: Optional[str], old: Any = None, new: Any = None) -> None:
    db.add(InvAuditLog(tenant_id=ctx.tenant_id, actor=ctx.username, ip_address=ctx.ip, action=action, entity_type=entity_type, entity_id=entity_id,
                       old_json=None if old is None else dumps(old), new_json=None if new is None else dumps(new), created_at=utcnow()))


def note(db: AsyncSession, ctx: InvContext, ref_type: str, ref_no: str, text: str) -> None:
    db.add(InvEvent(tenant_id=ctx.tenant_id, ref_type=ref_type, ref_no=ref_no, text=text[:600], actor=ctx.username, at=utcnow()))


async def history(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str) -> List[Dict]:
    rows = (await db.execute(select(InvEvent).where(InvEvent.tenant_id == tenant_id, InvEvent.ref_type == ref_type, InvEvent.ref_no == ref_no)
                             .order_by(InvEvent.at.desc(), InvEvent.id))).scalars().all()
    names = await people(db, [e.actor for e in rows])
    return [{"text": e.text, "at": e.at, "actor": names.get(e.actor, e.actor)} for e in rows]


async def tell(db: AsyncSession, tenant_id: str, recipient: Optional[str], message: str, *, ref: Tuple[str, str], once: Optional[str] = None) -> bool:
    """False when the same message has gone already."""
    if once and await db.scalar(select(InvMessage.id).where(InvMessage.tenant_id == tenant_id, InvMessage.dedupe_key == once)):
        return False
    db.add(InvMessage(tenant_id=tenant_id, recipient=recipient, message=message, ref_type=ref[0], ref_no=ref[1], dedupe_key=once, status="LOGGED_STAND_IN" if recipient else "NO_RECIPIENT"))
    return True


def keep_papers(db: AsyncSession, ctx: InvContext, ref_type: str, ref_no: str, refs: Optional[Iterable[str]], title: str) -> None:
    from .uploads import need_file
    refs = list(refs or [])
    for i, ref in enumerate(refs, start=1):
        need_file(ctx.tenant_id, ref, "One of the files did not arrive. Attach it again.")
        db.add(InvPaper(tenant_id=ctx.tenant_id, ref_type=ref_type, ref_no=ref_no, title=title if len(refs) == 1 else f"{title} {i}", file_ref=ref, added_by=ctx.username))


async def papers_of(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str) -> List[Dict]:
    rows = (await db.execute(select(InvPaper).where(InvPaper.tenant_id == tenant_id, InvPaper.ref_type == ref_type, InvPaper.ref_no == ref_no).order_by(InvPaper.added_at))).scalars().all()
    return [{"ref": p.file_ref, "title": p.title, "at": p.added_at} for p in rows]


# ------------------------------------------------------------------------------------------------
# Names beside codes
# ------------------------------------------------------------------------------------------------

async def items_of(db: AsyncSession, tenant_id: str, ids: Iterable[str]) -> Dict[str, InvItem]:
    ids = set(ids)
    return {i.id: i for i in (await db.execute(select(InvItem).where(InvItem.tenant_id == tenant_id, InvItem.id.in_(ids or {""})))).scalars().all()}


async def stores_of(db: AsyncSession, tenant_id: str) -> Dict[str, InvStore]:
    return {s.id: s for s in (await db.execute(select(InvStore).where(InvStore.tenant_id == tenant_id).order_by(InvStore.code))).scalars().all()}


async def bins_of(db: AsyncSession, tenant_id: str) -> Dict[str, InvBin]:
    return {b.id: b for b in (await db.execute(select(InvBin).where(InvBin.tenant_id == tenant_id))).scalars().all()}


async def wards_of(db: AsyncSession, tenant_id: str) -> Dict[str, Ward]:
    return {w.id: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == tenant_id).order_by(Ward.ward_number))).scalars().all()}


async def people(db: AsyncSession, usernames: Iterable[Optional[str]]) -> Dict[str, str]:
    """Sign-in name -> the person's name."""
    names = {u for u in usernames if u}
    rows = (await db.execute(select(User.username, User.full_name).where(User.username.in_(names or {""})))).all()
    return {**{u: "The system" if u in ("system", "system.seed") else u for u in names}, **{u: n for u, n in rows if n}}


async def load_item(db: AsyncSession, ctx: InvContext, code: str) -> InvItem:
    row = await db.scalar(select(InvItem).where(InvItem.tenant_id == ctx.tenant_id, func.upper(InvItem.code) == (code or "").strip().upper()))
    if row is None:
        raise not_found(f"Item {code} was not found.")
    return row


async def load_store(db: AsyncSession, ctx: InvContext, code: str, open_only: bool = True) -> InvStore:
    row = await db.scalar(select(InvStore).where(InvStore.tenant_id == ctx.tenant_id, func.upper(InvStore.code) == (code or "").strip().upper()))
    if row is None:
        raise not_found(f"Store {code} was not found.")
    if open_only and not row.is_active:
        raise bad_request(f"{row.name} is closed.")
    return row


async def load_bin(db: AsyncSession, ctx: InvContext, store: InvStore, code: Optional[str]) -> str:
    """The shelf's id, or '' when none was given."""
    if not (code or "").strip():
        return ""
    row = await db.scalar(select(InvBin).where(InvBin.store_id == store.id, func.upper(InvBin.code) == code.strip().upper(), InvBin.is_active.is_(True)))
    if row is None:
        raise bad_request(f"{store.name} has no shelf {code}.")
    return row.id

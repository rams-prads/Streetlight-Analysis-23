"""
Who is looking at the City Map, and what each module lets them see.

The map has no permissions of its own: each layer belongs to a module and is shown only when the user has that module and the
module's own permission check (PtxContext.can / WaterContext.can / TrlContext.can, overrides included) says yes. The module contexts are built
exactly as the modules build them, so ward and zone scope apply on the map just as they do on the module's screens. A user who
lacks one module simply does not get its layers; the rest of the map still works.
"""
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional, Set

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.bpm.rules import Ctx as BpmContext
from app.api.v1.fnc import Ctx as FncContext
from app.api.v1.ptx.common import ADMIN, PtxContext, ptx_context
from app.api.v1.tpl.common import TplContext, tpl_context
from app.api.v1.trl.common import TrlContext, trl_context
from app.api.v1.uch.common import UchContext, uch_context
from app.api.v1.water.common import WaterContext, water_context
from app.core.auth import get_current_tenant, get_current_user
from app.db.models import User
from app.db.session import get_read_db

CITIZEN_ROLES = {"citizen"}


@dataclass
class GisContext:
    tenant_id: str
    sub_tenant_id: Optional[str]
    username: str
    roles: Set[str]
    modules: Set[str]
    ptx: Optional[PtxContext]
    water: Optional[WaterContext]
    trl: Optional[TrlContext] = None
    fnc: Optional[FncContext] = None
    uch: Optional[UchContext] = None
    tpl: Optional[TplContext] = None
    bpm: Optional[BpmContext] = None
    memo: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_admin(self) -> bool:
        return bool(self.roles & ADMIN)

    @property
    def is_citizen(self) -> bool:
        """A citizen only (no staff role alongside): they see their own places and public boundaries, nothing else."""
        return bool(self.roles) and self.roles <= CITIZEN_ROLES

    def module_ctx(self, module: str):
        return {"PTX": self.ptx, "WTR": self.water, "TRL": self.trl, "FNC": self.fnc, "UCH": self.uch, "TPL": self.tpl, "BPM": self.bpm}.get(module)

    def can(self, module: str, permission: Optional[str]) -> bool:
        ctx = self.module_ctx(module)
        if module in ("FNC", "BPM"):  # these two check the office's roles, not named permissions
            return ctx is not None and ctx.staff
        return ctx is not None and (permission is None or ctx.can(permission))

    async def once(self, key: str, make: Callable[[], Awaitable[Any]]) -> Any:
        """Runs a query once per request, however many layers or answers need it."""
        if key not in self.memo:
            self.memo[key] = await make()
        return self.memo[key]

    @property
    def cache_scope(self) -> str:
        return f"stats:tenant:{self.tenant_id}:sub:{self.sub_tenant_id or self.tenant_id}"


async def _user_modules(db: AsyncSession, username: str, roles: Set[str]) -> Set[str]:
    """The modules the user works in: the same list the service switcher shows them (User.assigned_modules)."""
    if roles & ADMIN:
        return {"PTX", "WTR", "TRL", "FNC", "UCH", "TPL", "BPM"}
    assigned = await db.scalar(select(User.assigned_modules).where(User.username == username))
    if assigned is None:
        from app.api.v1.auth import ROLE_DEFAULT_MODULES  # a token user with no local account: the role's usual modules
        role = next(iter(roles), "citizen")
        assigned = ROLE_DEFAULT_MODULES.get(role, ROLE_DEFAULT_MODULES["citizen"])
    return {m.strip().upper() for m in (assigned or "").split(",") if m.strip()}


async def gis_context(
    request: Request,
    tenant_id: str = Depends(get_current_tenant),
    user: Dict = Depends(get_current_user),
    x_sub_tenant_id: Optional[str] = Header(None, alias="X-Sub-Tenant-ID"),
    db: AsyncSession = Depends(get_read_db),
) -> GisContext:
    roles = set(user.get("realm_access", {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    username = user.get("preferred_username") or user.get("email") or user.get("sub") or "unknown"
    modules = await _user_modules(db, username, roles)
    ptx = await ptx_context(request, tenant_id, user, x_sub_tenant_id, db) if "PTX" in modules else None
    water = await water_context(request, tenant_id, user, x_sub_tenant_id, db) if "WTR" in modules else None
    trl = await trl_context(request, tenant_id, user, db) if "TRL" in modules else None
    uch = await uch_context(request, tenant_id, user, db) if "UCH" in modules else None
    tpl = await tpl_context(request, tenant_id, user, db) if "TPL" in modules else None
    sub = (x_sub_tenant_id or "").strip().upper() or None
    fnc = FncContext(tenant_id, sub, user) if "FNC" in modules else None
    bpm = BpmContext(tenant_id, sub, user) if "BPM" in modules else None
    return GisContext(tenant_id=tenant_id, sub_tenant_id=sub, username=username,
                      roles=roles, modules=modules, ptx=ptx, water=water, trl=trl, fnc=fnc, uch=uch, tpl=tpl, bpm=bpm)

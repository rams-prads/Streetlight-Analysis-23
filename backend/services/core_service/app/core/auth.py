import logging
import re
import time
from typing import Dict, Iterable, List, Optional, Set, Tuple
from fastapi import Depends, HTTPException, Security, status, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import httpx
from jose import jwt, JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.db.session import get_read_db

logger = logging.getLogger(__name__)
security = HTTPBearer(auto_error=False)

# Only these roles work across every state and city (Level 0). A module's own administrator (system_admin) is a city role.
PLATFORM_ADMIN_ROLES: Set[str] = {"super_admin"}
# The placeholder city the console sends when a state officer works across the whole state ("Statewide Directorate").
STATEWIDE = "ALL"
# A state or city code: letters, digits, '-' and '_' (state tenant ids are UUIDs). The code also names folders on disk.
_TENANT_CODE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,63}$")

_jwks_cache: Optional[Dict] = None
# When Keycloak is unreachable, skip retrying for this long so requests don't each wait on it.
_JWKS_RETRY_SECONDS = 300
_jwks_failed_at: Optional[float] = None


def _dev_bypass() -> bool:
    """The no-token demo officer and unchecked Keycloak tokens: development only, and only when switched on by hand."""
    return settings.is_development and settings.AUTH_DEV_BYPASS


async def get_keycloak_jwks() -> Dict:
    global _jwks_cache, _jwks_failed_at
    if _jwks_cache:
        return _jwks_cache
    if _jwks_failed_at is not None and time.monotonic() - _jwks_failed_at < _JWKS_RETRY_SECONDS:
        return {}
    jwks_url = f"{settings.KEYCLOAK_URL}/realms/{settings.KEYCLOAK_REALM}/protocol/openid-connect/certs"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(jwks_url)
            if resp.status_code == 200:
                _jwks_cache = resp.json()
                return _jwks_cache
    except Exception as e:
        logger.warning(f"Failed to fetch Keycloak JWKS from {jwks_url}: {e}")
    _jwks_failed_at = time.monotonic()
    return {}


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security)
) -> Dict:
    if not credentials:
        # A demo officer for local development only, when AUTH_DEV_BYPASS=true is set by hand. Never a platform administrator.
        if _dev_bypass():
            return {
                "preferred_username": "officer@gwmc.gov.in",
                "email": "officer@gwmc.gov.in",
                "name": "Ramesh Reddy (Officer Dev Mode)",
                "realm_access": {"roles": ["revenue_officer"]},
                "tenant_id": settings.DEFAULT_TENANT_ID,
                "assigned_zone": "Zone-1",
                "assigned_ward": "Ward-14"
            }
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    # 1. First check if token is signed with our internal SSO secret
    from app.core.security import decode_access_token
    internal_payload = decode_access_token(token)
    if internal_payload:
        return internal_payload

    # 2. Check Keycloak JWKS
    jwks = await get_keycloak_jwks()

    if not jwks:
        if _dev_bypass():
            # Local development with Keycloak not running: read the token's claims without checking its signature.
            try:
                return jwt.get_unverified_claims(token)
            except Exception:
                pass
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        unverified_header = jwt.get_unverified_header(token)
        rsa_key = {}
        for key in jwks.get("keys", []):
            if key.get("kid") == unverified_header.get("kid"):
                rsa_key = {
                    "kty": key["kty"],
                    "kid": key["kid"],
                    "use": key.get("use"),
                    "n": key["n"],
                    "e": key["e"]
                }
                break

        if rsa_key:
            payload = jwt.decode(
                token,
                rsa_key,
                algorithms=["RS256"],
                audience=settings.KEYCLOAK_CLIENT_ID,
                options={"verify_aud": False}
            )
            return payload
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to find appropriate signing key"
        )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def user_roles(user: Optional[Dict]) -> Set[str]:
    """Every role a signed-in user holds: the token's realm roles plus a plain 'role' claim if there is one."""
    if not user:
        return set()
    roles = set((user.get("realm_access") or {}).get("roles", []) or [])
    if user.get("role"):
        roles.add(user["role"])
    return roles


def is_platform_admin(user: Optional[Dict]) -> bool:
    return bool(user_roles(user) & PLATFORM_ADMIN_ROLES)


def require_roles(allowed_roles: List[str]):
    async def role_checker(user: Dict = Depends(get_current_user)) -> Dict:
        roles = user_roles(user)
        if roles & set(allowed_roles) or roles & PLATFORM_ADMIN_ROLES:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Operation requires one of the following roles: {allowed_roles}"
        )
    return role_checker


async def require_platform_admin(user: Dict = Depends(get_current_user)) -> Dict:
    """The Level 0 administration console (tenants, IAM, catalogue, fleet, backups, audit vault, security): platform admins only."""
    if not is_platform_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only a platform administrator may use the administration console.")
    return user


# ------------------------------------------------------------------------------------------------------------------------------
# Which states and cities a signed-in user may work in
# ------------------------------------------------------------------------------------------------------------------------------

_DIRECTORY_TTL_SECONDS = 60
_directory_cache: Optional[Tuple[float, Dict[str, str], Dict[str, str]]] = None


async def _tenant_directory(db: AsyncSession) -> Tuple[Dict[str, str], Dict[str, str]]:
    """(city -> its state code, state code or state tenant id -> state code), all upper case, kept for a minute."""
    global _directory_cache
    now = time.monotonic()
    if _directory_cache and now - _directory_cache[0] < _DIRECTORY_TTL_SECONDS:
        return _directory_cache[1], _directory_cache[2]
    from app.db.models import StateTenant, Tenant
    city_state: Dict[str, str] = {}
    state_alias: Dict[str, str] = {}
    for tenant_id, state_code in (await db.execute(select(Tenant.tenant_id, Tenant.state_code))).all():
        if tenant_id:
            city_state[tenant_id.strip().upper()] = (state_code or "").strip().upper()
    for tenant_id, state_code in (await db.execute(select(StateTenant.tenant_id, StateTenant.state_code))).all():
        code = (state_code or "").strip().upper()
        if code:
            state_alias[code] = code
            if tenant_id:
                state_alias[tenant_id.strip().upper()] = code
    _directory_cache = (now, city_state, state_alias)
    return city_state, state_alias


def forget_tenant_directory() -> None:
    """Call after adding or moving a state or city so access follows at once rather than within a minute."""
    global _directory_cache
    _directory_cache = None


def _split(values: Iterable) -> Set[str]:
    out: Set[str] = set()
    for value in values:
        if isinstance(value, (list, tuple, set)):
            out |= _split(value)
        elif value:
            out |= {part.strip().upper() for part in str(value).split(",") if part.strip()}
    return out


async def accessible_tenants(db: AsyncSession, user: Dict) -> Set[str]:
    """
    The tenant codes this user may name in X-Tenant-ID (platform admins may name any, so this is not used for them):
    - their own city or state, and any extra scope their sign-in carried (tenant_scope, from the user directory);
    - for a state scope: the state, its state tenant id, every city in that state, and the statewide placeholder;
    - for a city scope: the city and its parent state code (the console's frame sends the state for some calls).
    """
    if "_tenant_scope_cache" in user:
        return user["_tenant_scope_cache"]
    scopes = _split([user.get("home_tenant_id") or user.get("tenant_id"), user.get("tenant_scope")])
    city_state, state_alias = await _tenant_directory(db)
    allowed: Set[str] = set()
    for scope in scopes:
        if scope in state_alias:
            state = state_alias[scope]
            allowed |= {scope, state, STATEWIDE}
            allowed |= {alias for alias, code in state_alias.items() if code == state}
            allowed |= {city for city, code in city_state.items() if code == state}
        else:
            allowed.add(scope)
            if city_state.get(scope):
                allowed.add(city_state[scope])
    user["_tenant_scope_cache"] = allowed
    return allowed


async def ensure_tenant_access(db: AsyncSession, user: Dict, tenant_code: Optional[str]) -> None:
    """Refuses (403) when this user may not act on the named state or city."""
    code = (tenant_code or "").strip().upper()
    if not code or is_platform_admin(user):
        return
    if code not in await accessible_tenants(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"You do not have access to '{code}'. Ask your administrator to add it to your account.")


async def get_current_tenant(
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    user: Dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_read_db),
) -> str:
    """
    Multi-tenant SaaS Context Resolver:
    1. HTTP Header 'X-Tenant-ID' (switches the state or city being worked in), only if this user may work there:
       a platform admin anywhere, everyone else within their own city or state (see accessible_tenants). Otherwise 403.
    2. Tenant ID embedded in authenticated JWT / user token
    3. Fallback to DEFAULT_TENANT_ID
    """
    home = str(user.get("home_tenant_id") or user.get("tenant_id") or "").strip().upper() if user else ""
    if user is not None and "home_tenant_id" not in user:
        user["home_tenant_id"] = home  # the token's own tenant, kept before the line below replaces tenant_id
    if x_tenant_id and x_tenant_id.strip():
        resolved = x_tenant_id.strip().upper()
        if not _TENANT_CODE.match(resolved):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Tenant-ID is not a valid state or city code.")
        await ensure_tenant_access(db, user, resolved)
        if user is not None:
            user["tenant_id"] = resolved
        return resolved
    if home:
        return home
    return settings.DEFAULT_TENANT_ID

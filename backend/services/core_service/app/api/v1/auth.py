from typing import List, Optional, Dict
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from app.db.session import get_read_db, get_write_db
from app.db.models import User, StateTenant, Tenant, GlobalUserProfile
from app.schemas.auth import (
    SignInRequest, SignUpRequest, AuthResponse, UserProfileResponse, ModuleMetadata,
    AccessibleTenant, AccessibleUlb
)
from app.core.security import hash_password, verify_password, create_access_token, MIN_PASSWORD_LENGTH
from app.core.auth import get_current_user
from app.core.config import settings

router = APIRouter(prefix="/auth", tags=["Authentication & SSO"])

# Official 19 Municipal Modules Catalogue
OFFICIAL_MODULES: List[Dict] = [
    {
        "code": "PTX",
        "name": "Property Tax & Revenue Management",
        "domain": "Revenue & Billing",
        "phase": 1,
        "icon": "ptx",
        "description": "Look up properties, raise tax bills, take payments and follow up dues",
        "route": "/modules/ptx"
    },
    {
        "code": "WTR",
        "name": "Water, Sewerage & Utility Billing",
        "domain": "Revenue & Billing",
        "phase": 1,
        "icon": "wtr",
        "description": "Water connections, meter readings, water bills and payments",
        "route": "/modules/wtr"
    },
    {
        "code": "GRV",
        "name": "Citizen Service Desk, Grievance & RTI",
        "domain": "Citizen Engagement & Welfare",
        "phase": 1,
        "icon": "grv",
        "description": "Log and follow up citizen complaints and RTI requests",
        "route": "/modules/grv"
    },
    {
        "code": "FIN",
        "name": "Finance & Accounting",
        "domain": "Finance & Administration",
        "phase": 1,
        "icon": "fin",
        "description": "Vouchers, ledgers, cash and bank book and trial balance",
        "route": "/modules/fin"
    },
    {
        "code": "DMS",
        "name": "Document Management System",
        "domain": "Finance & Administration",
        "phase": 1,
        "icon": "dms",
        "description": "Store, find and sign official documents",
        "route": "/modules/dms"
    },
    {
        "code": "TRL",
        "name": "Trade Licence Management",
        "domain": "Revenue & Billing",
        "phase": 2,
        "icon": "trl",
        "description": "Issue and renew trade licences, and collect their fees",
        "route": "/modules/trl"
    },
    {
        "code": "UCH",
        "name": "User Charges Management",
        "domain": "Revenue & Billing",
        "phase": 2,
        "icon": "uch",
        "description": "Collect sanitation, parking and advertisement charges",
        "route": "/modules/uch"
    },
    {
        "code": "BPM",
        "name": "Building Permission Management",
        "domain": "Planning & Regulation",
        "phase": 2,
        "icon": "bpm",
        "description": "Check and approve building plans and occupancy certificates",
        "route": "/modules/bpm"
    },
    {
        "code": "TPL",
        "name": "Town Planning",
        "domain": "Planning & Regulation",
        "phase": 2,
        "icon": "tpl",
        "description": "Zoning, layouts and land schemes in the city plan",
        "route": "/modules/tpl"
    },
    {
        "code": "FNC",
        "name": "Fire NOC Management",
        "domain": "Planning & Regulation",
        "phase": 2,
        "icon": "fnc",
        "description": "Apply for and track fire safety certificates (Fire NOC)",
        "route": "/modules/fnc"
    },
    {
        "code": "SWM",
        "name": "Solid Waste Management",
        "domain": "Infrastructure & Field Ops",
        "phase": 3,
        "icon": "swm",
        "description": "Garbage collection routes, bins and vehicles",
        "route": "/modules/swm"
    },
    {
        "code": "ENG",
        "name": "Engineering Project Management",
        "domain": "Infrastructure & Field Ops",
        "phase": 3,
        "icon": "eng",
        "description": "Estimates, measurements and contractor bills for public works",
        "route": "/modules/eng"
    },
    {
        "code": "SLM",
        "name": "Street Light Management",
        "domain": "Infrastructure & Field Ops",
        "phase": 3,
        "icon": "slm",
        "description": "Street light faults, dark spots and power use",
        "route": "/modules/slm"
    },
    {
        "code": "PRK",
        "name": "Parks & Horticulture Management",
        "domain": "Infrastructure & Field Ops",
        "phase": 3,
        "icon": "prk",
        "description": "Parks, trees and green spaces",
        "route": "/modules/prk"
    },
    {
        "code": "INV",
        "name": "Inventory & Stores Management",
        "domain": "Finance & Administration",
        "phase": 3,
        "icon": "inv",
        "description": "Stock in municipal stores, purchases and disposals",
        "route": "/modules/inv"
    },
    {
        "code": "HRM",
        "name": "Payroll & HR Management",
        "domain": "Finance & Administration",
        "phase": 4,
        "icon": "hrm",
        "description": "Staff records, attendance and salaries",
        "route": "/modules/hrm"
    },
    {
        "code": "MPM",
        "name": "Municipal Property Management",
        "domain": "Revenue & Billing",
        "phase": 4,
        "icon": "mpm",
        "description": "Municipal land, shops and their rents",
        "route": "/modules/mpm"
    },
    {
        "code": "LGL",
        "name": "Legal Case Management",
        "domain": "Planning & Regulation",
        "phase": 4,
        "icon": "lgl",
        "description": "Court cases, hearings and advocates",
        "route": "/modules/lgl"
    },
    {
        "code": "GSC",
        "name": "Government Schemes Management",
        "domain": "Citizen Engagement & Welfare",
        "phase": 4,
        "icon": "gsc",
        "description": "Housing, street-vendor loans and other schemes for citizens",
        "route": "/modules/gsc"
    }
]

ROLE_DEFAULT_MODULES: Dict[str, str] = {
    "super_admin": ",".join([m["code"] for m in OFFICIAL_MODULES]),
    "revenue_officer": "PTX,WTR,TRL,UCH,MPM,FIN,DMS",
    "town_planner": "BPM,TPL,FNC,DMS,LGL",
    "engineering_officer": "ENG,SLM,SWM,PRK,INV,DMS",
    "citizen": "GRV,PTX,WTR,TRL,GSC,DMS"
}

# Anyone may register, but only as a citizen of a city that exists. Staff accounts (officers, planners, administrators) are made
# by an administrator in Identity & Access Management, never by signing up: the role sent with a sign-up is not trusted.
SELF_SIGNUP_ROLE = "citizen"


def _directory_scope(gup: Optional[GlobalUserProfile]) -> Optional[str]:
    """The cities (or, for a state officer, the state) a directory entry gives its user, comma separated: the city wins
    when both are filled in, because the state there only says which state the city belongs to."""
    if not gup:
        return None
    ulb = (gup.ulb_tenant_id or "").strip()
    state = (gup.state_tenant_id or "").strip()
    return ulb or state or None


def _token_claims(user: User, modules: List[str], scope: Optional[str]) -> Dict:
    return {
        "sub": user.id,
        "preferred_username": user.username,
        "email": user.email,
        "name": user.full_name,
        "realm_access": {"roles": [user.role]},
        "tenant_id": user.tenant_id,
        "tenant_scope": [p.strip().upper() for p in (scope or user.tenant_id or "").split(",") if p.strip()],
        "assigned_modules": modules,
    }


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(payload: SignUpRequest, db: AsyncSession = Depends(get_write_db)):
    if (payload.role or SELF_SIGNUP_ROLE).strip().lower() != SELF_SIGNUP_ROLE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only citizens can register here. Staff accounts are created by your administrator."
        )
    if len(payload.password or "") < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )
    username = payload.username.strip()
    email = str(payload.email).lower().strip()
    if not username or not payload.fullName.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Name and username are required.")

    # Check duplicate (the username is checked against emails too, because either one signs in)
    existing = await db.scalar(
        select(User).where(or_(User.username == username, User.email == email, User.email == username.lower()))
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username or email already registered"
        )

    # A citizen belongs to a city (ULB) that exists; a state code or an unknown name is refused.
    user_tenant = (payload.tenantId or settings.DEFAULT_TENANT_ID).strip().upper()
    city = await db.scalar(select(Tenant).where(Tenant.tenant_id == user_tenant))
    if not city:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{user_tenant}' is not a city on this platform. Choose your city and try again."
        )

    modules = ROLE_DEFAULT_MODULES[SELF_SIGNUP_ROLE]
    user = User(
        tenant_id=city.tenant_id,
        username=username,
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.fullName.strip(),
        role=SELF_SIGNUP_ROLE,
        assigned_modules=modules,
        assigned_zone=payload.assignedZone,
        assigned_ward=payload.assignedWard
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    modules_list = [m for m in user.assigned_modules.split(",") if m]
    accessToken = create_access_token(_token_claims(user, modules_list, None))

    userProfile = UserProfileResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        fullName=user.full_name,
        role=user.role,
        tenantId=user.tenant_id,
        assignedModules=modules_list,
        assignedZone=user.assigned_zone,
        assignedWard=user.assigned_ward
    )

    accessible_tenants = await _get_accessible_tenants(db, user.role, user.tenant_id)
    return AuthResponse(accessToken=accessToken, user=userProfile, accessibleTenants=accessible_tenants)

async def _get_accessible_tenants(
    db: AsyncSession, user_role: str, user_tenant_id: Optional[str]
) -> List[AccessibleTenant]:
    """
    100% database-driven resolution of Level 1 State Tenants and Level 2 child ULBs.
    No hardcoded fallbacks.
    """
    state_tenants = (await db.scalars(select(StateTenant).order_by(StateTenant.state_name))).all()
    all_ulbs = (await db.scalars(select(Tenant).order_by(Tenant.name))).all()

    ulbs_by_state: Dict[str, List[AccessibleUlb]] = {}
    for u in all_ulbs:
        st_code = (u.state_code or "").strip().upper()
        if st_code not in ulbs_by_state:
            ulbs_by_state[st_code] = []
        ulbs_by_state[st_code].append(
            AccessibleUlb(
                code=u.tenant_id,
                name=u.name,
                ulbType="Municipal Corporation",
                district=u.district,
                stateCode=st_code,
            )
        )

    accessible_tenants: List[AccessibleTenant] = []
    for st in state_tenants:
        st_code = (st.state_code or "").strip().upper()
        st_ulbs = ulbs_by_state.get(st_code, [])
        accessible_tenants.append(
            AccessibleTenant(
                stateCode=st_code,
                stateName=st.state_name,
                status=st.status,
                ulbs=st_ulbs,
            )
        )

    # Scoped filtering for non-superadmin users
    if user_role != "super_admin":
        if not user_tenant_id:
            return []
        targets = [x.strip().upper() for x in user_tenant_id.split(",") if x.strip()]
        filtered: List[AccessibleTenant] = []
        for t in accessible_tenants:
            if t.stateCode in targets:
                filtered.append(t)
            else:
                matched_ulbs = [u for u in t.ulbs if u.code.strip().upper() in targets]
                if matched_ulbs:
                    filtered.append(
                        AccessibleTenant(
                            stateCode=t.stateCode,
                            stateName=t.stateName,
                            status=t.status,
                            ulbs=matched_ulbs,
                        )
                    )
        return filtered

    return accessible_tenants

@router.post("/signin", response_model=AuthResponse)
async def signin(payload: SignInRequest, db: AsyncSession = Depends(get_write_db)):
    identifier = payload.identifier
    if not identifier:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Official Email or Username is required."
        )
    user = await db.scalar(
        select(User).where(or_(User.username == identifier, User.email == identifier.lower()))
    )

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials. Please verify your username/email and password."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated. Contact Municipal Administrator."
        )

    # Issue SSO JWT Token, carrying the cities (or state) this user may work in
    modulesList = [m.strip() for m in user.assigned_modules.split(",") if m.strip()]
    gup_rec = await db.scalar(select(GlobalUserProfile).where(GlobalUserProfile.email == user.email))
    effective_tenant = _directory_scope(gup_rec) or user.tenant_id
    accessToken = create_access_token(_token_claims(user, modulesList, effective_tenant))

    userProfile = UserProfileResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        fullName=user.full_name,
        role=user.role,
        tenantId=user.tenant_id,
        assignedModules=modulesList,
        assignedZone=user.assigned_zone,
        assignedWard=user.assigned_ward
    )

    accessible_tenants = await _get_accessible_tenants(db, user.role, effective_tenant)
    return AuthResponse(accessToken=accessToken, user=userProfile, accessibleTenants=accessible_tenants)

@router.get("/me", response_model=UserProfileResponse)
async def get_me(user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_read_db)):
    username = user.get("preferred_username") or user.get("username")
    db_user = await db.scalar(select(User).where(User.username == username))
    
    if db_user:
        modules = [m.strip() for m in db_user.assigned_modules.split(",") if m.strip()]
        return UserProfileResponse(
            id=db_user.id,
            username=db_user.username,
            email=db_user.email,
            fullName=db_user.full_name,
            role=db_user.role,
            tenantId=db_user.tenant_id,
            assignedModules=modules,
            assignedZone=db_user.assigned_zone,
            assignedWard=db_user.assigned_ward
        )

    # Fallback to token claims
    roles = user.get("realm_access", {}).get("roles", ["citizen"])
    role = roles[0] if roles else "citizen"
    assigned = user.get("assigned_modules") or ROLE_DEFAULT_MODULES.get(role, ROLE_DEFAULT_MODULES["citizen"]).split(",")

    return UserProfileResponse(
        id="dev-user-id",
        username=user.get("preferred_username", "officer@gwmc.gov.in"),
        email=user.get("email", "officer@gwmc.gov.in"),
        fullName=user.get("name", "Ramesh Reddy"),
        role=role,
        tenantId=user.get("tenant_id", settings.DEFAULT_TENANT_ID),
        assignedModules=assigned,
        assignedZone=user.get("assigned_zone", "Zone-1"),
        assignedWard=user.get("assigned_ward", "Ward-14")
    )

@router.get("/modules", response_model=List[ModuleMetadata])
async def list_modules_for_user(user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_read_db)):
    username = user.get("preferred_username") or user.get("username")
    db_user = await db.scalar(select(User).where(User.username == username))

    allowed_set = set()
    if db_user:
        allowed_set = {m.strip() for m in db_user.assigned_modules.split(",") if m.strip()}
    else:
        roles = user.get("realm_access", {}).get("roles", [])
        if "super_admin" in roles:
            allowed_set = {m["code"] for m in OFFICIAL_MODULES}
        else:
            def_mods = ROLE_DEFAULT_MODULES.get(roles[0] if roles else "citizen", ROLE_DEFAULT_MODULES["citizen"])
            allowed_set = {m.strip() for m in def_mods.split(",") if m.strip()}

    response: List[ModuleMetadata] = []
    for mod in OFFICIAL_MODULES:
        hasAccess = mod["code"] in allowed_set or "super_admin" in user.get("realm_access", {}).get("roles", [])
        response.append(
            ModuleMetadata(
                code=mod["code"],
                name=mod["name"],
                domain=mod["domain"],
                phase=mod["phase"],
                icon=mod["icon"],
                description=mod["description"],
                hasAccess=hasAccess,
                route=mod["route"]
            )
        )
    return response

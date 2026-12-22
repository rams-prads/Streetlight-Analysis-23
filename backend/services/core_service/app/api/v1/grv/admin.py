"""
What a person may do in Grievances and the code lists the screens need; departments and categories (who receives what, time
limits) kept by the grievance cell; city rules; mobile number check by one-time code (GRV-G02); photos; the message log.
"""
import datetime
import hashlib
import os
import re
import secrets
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from fastapi import APIRouter, Body, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings as app_settings
from app.db.grv_models import GrvCategory, GrvCategoryRule, GrvDepartment, GrvNotification, GrvOtp, GrvSetting, GrvSubcategory, utcnow
from app.db.models import User
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import CategoryUpdate, DepartmentUpdate, OtpCheck, OtpSend
from .common import (
    CHANNELS, DEFAULT_SETTINGS, PERMISSIONS, SETTING_DESCRIPTIONS, GrvContext, bad_request, departments, dumps, get_setting,
    grv_context, loads, notify, not_found, page, people, short_name, ward_maps,
)
from .guarantee import check_law, law_in_force
from .taxonomy import kind_rules, sub_dict, subcategories

router = APIRouter()

STORAGE_DIR = Path(os.getenv("GRV_STORAGE_DIR", Path(__file__).resolve().parents[4] / "storage" / "grv"))
ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
REF_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")


def category_dict(c: GrvCategory, rule: Optional[GrvCategoryRule] = None, subs: Iterable[GrvSubcategory] = ()) -> Dict[str, Any]:
    return {"code": c.code, "departmentCode": c.department_code, "nameEn": c.name_en, "nameTe": c.name_te, "slaHours": c.sla_hours,
            "defaultPriority": c.default_priority, "keywords": loads(c.keywords_json, []), "icon": c.icon, "isActive": c.is_active,
            "requestType": rule.request_type if rule else "COMPLAINT", "moduleCode": rule.module_code if rule else None,
            "subcategories": [sub_dict(s) for s in subs if s.is_active]}


async def department_list(db: AsyncSession, tenant_id: str, with_people: bool) -> list:
    depts = await departments(db, tenant_id)
    cats = (await db.execute(select(GrvCategory).where(GrvCategory.tenant_id == tenant_id)
                             .order_by(GrvCategory.sort_order, GrvCategory.code))).scalars().all()
    rules, subs = await kind_rules(db, tenant_id), await subcategories(db, tenant_id)
    names: Dict[str, str] = {}
    if with_people:
        everyone = [u for d in depts.values() for u in [d.officer_username, *loads(d.field_usernames_json, []),
                                                         *loads(d.escalation_json, []), *loads(d.ward_assignees_json, {}).values()]]
        names = await people(db, everyone)
    out = []
    for d in depts.values():
        item = {"code": d.code, "nameEn": d.name_en, "nameTe": d.name_te, "isActive": d.is_active,
                "categories": [category_dict(c, rules.get(c.code), [s for (k, _), s in subs.items() if k == c.code])
                               for c in cats if c.department_code == d.code]}
        if with_people:
            def person(u: Optional[str]):
                return {"username": u, "name": short_name(names.get(u)) or u} if u else None
            item.update({
                "officer": person(d.officer_username),
                "field": [person(u) for u in loads(d.field_usernames_json, [])],
                "wardAssignees": {w: person(u) for w, u in (loads(d.ward_assignees_json, {}) or {}).items()},
                "escalation": [person(u) for u in loads(d.escalation_json, [])],
            })
        out.append(item)
    return out


@router.get("/me")
async def my_grievance_access(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """What the signed-in person may do in Grievances, and the code lists the screens need."""
    wards = sorted((await ward_maps(db, ctx.tenant_id)).values(), key=lambda w: w["wardNumber"])
    full = await db.scalar(select(User.full_name).where(User.username == ctx.username))
    permissions = {p for p in PERMISSIONS if ctx.can(p)}
    if not ctx.can("settings.manage") and await law_in_force(db, ctx.tenant_id) is None:
        permissions.discard("guarantee.view")  # no law here: officers are not shown an empty page for it
    return {
        "username": ctx.username, "name": short_name(full) or ctx.username, "roles": sorted(ctx.roles), "tenantId": ctx.tenant_id,
        "permissions": sorted(permissions), "officerOf": sorted(ctx.officer_of),
        "fieldOf": sorted(ctx.field_of), "cityWide": ctx.city_wide, "isCitizen": ctx.is_citizen_only,
        "departments": await department_list(db, ctx.tenant_id, with_people=not ctx.is_citizen_only),
        "wards": wards, "channels": CHANNELS,
        "reopenDays": await get_setting(db, ctx.tenant_id, "reopen.days"),
        "extension": await get_setting(db, ctx.tenant_id, "extension"),
        "petition": await get_setting(db, ctx.tenant_id, "petition"),
    }


@router.get("/departments")
async def list_departments(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    return await department_list(db, ctx.tenant_id, with_people=not ctx.is_citizen_only)


@router.patch("/categories/{code}")
async def update_category(code: str, payload: CategoryUpdate, ctx: GrvContext = Depends(grv_context),
                          db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    c = await db.scalar(select(GrvCategory).where(GrvCategory.tenant_id == ctx.tenant_id, GrvCategory.code == code.upper()))
    if c is None:
        raise not_found("That kind of complaint was not found.")
    if payload.sla_hours is not None:
        c.sla_hours = payload.sla_hours
    if payload.default_priority is not None:
        c.default_priority = payload.default_priority
    if payload.is_active is not None:
        c.is_active = payload.is_active
    if payload.name_en:
        c.name_en = payload.name_en.strip()
    if payload.name_te:
        c.name_te = payload.name_te.strip()
    if payload.keywords is not None:
        c.keywords_json = dumps([k.strip().lower() for k in payload.keywords if k and k.strip()])
    await db.commit()
    return category_dict(c)


@router.patch("/departments/{code}")
async def update_department(code: str, payload: DepartmentUpdate, ctx: GrvContext = Depends(grv_context),
                            db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    d = await db.scalar(select(GrvDepartment).where(GrvDepartment.tenant_id == ctx.tenant_id, GrvDepartment.code == code.upper()))
    if d is None:
        raise not_found("That department was not found.")
    named = [payload.officer_username] + (payload.field_usernames or []) + (payload.escalation or []) + list((payload.ward_assignees or {}).values())
    named = sorted({u.strip() for u in named if u and u.strip()})
    if named:
        found = set((await db.execute(select(User.username).where(User.username.in_(named), User.is_active.is_(True)))).scalars().all())
        missing = [u for u in named if u not in found]
        if missing:
            raise bad_request("No active account for: " + ", ".join(missing) + ".")
    if payload.officer_username is not None:
        d.officer_username = payload.officer_username.strip() or None
    if payload.field_usernames is not None:
        d.field_usernames_json = dumps([u.strip() for u in payload.field_usernames if u.strip()])
    if payload.ward_assignees is not None:
        d.ward_assignees_json = dumps({str(k): v.strip() for k, v in payload.ward_assignees.items() if v and v.strip()})
    if payload.escalation is not None:
        d.escalation_json = dumps([u.strip() for u in payload.escalation if u.strip()])
    if payload.is_active is not None:
        d.is_active = payload.is_active
    await db.commit()
    return next(x for x in await department_list(db, ctx.tenant_id, with_people=True) if x["code"] == d.code)


@router.get("/settings")
async def list_settings(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    if not ctx.can("settings.manage"):
        ctx.require("log.view")
    return [{"key": k, "value": await get_setting(db, ctx.tenant_id, k), "description": SETTING_DESCRIPTIONS.get(k, "")}
            for k in DEFAULT_SETTINGS]


def _same_shape(default: Any, value: Any) -> bool:
    """A new setting value has the same fields as the default, each of the same kind (numbers may be whole or not)."""
    number = (int, float)
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(default, bool) and isinstance(value, bool)
    if isinstance(default, number):
        return isinstance(value, number) and value >= 0
    if isinstance(default, dict):
        return isinstance(value, dict) and set(value) >= set(default) and all(_same_shape(default[k], value[k]) for k in default)
    if isinstance(default, list):
        return isinstance(value, list) and (not default or all(_same_shape(default[0], v) for v in value))
    return type(value) is type(default)


@router.put("/settings/{key}")
async def save_setting(key: str, value: Any = Body(..., embed=True), ctx: GrvContext = Depends(grv_context),
                       db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    if key not in DEFAULT_SETTINGS:
        raise not_found("Unknown setting.")
    if not _same_shape(DEFAULT_SETTINGS[key], value):
        raise bad_request("That value is not the right kind for this setting: keep every field, with numbers where numbers are.")
    if key == "guarantee":
        check_law(value)
    row = await db.scalar(select(GrvSetting).where(GrvSetting.tenant_id == ctx.tenant_id, GrvSetting.key == key))
    if row is None:
        db.add(GrvSetting(tenant_id=ctx.tenant_id, key=key, value_json=dumps(value), updated_by=ctx.username))
    else:
        row.value_json, row.updated_by = dumps(value), ctx.username
    await db.commit()
    return {"key": key, "value": value}


@router.get("/staff")
async def assignable_staff(department_code: str = Query(..., alias="departmentCode"), ctx: GrvContext = Depends(grv_context),
                           db: AsyncSession = Depends(get_read_db)):
    """The people a department's complaints can be given to: its officer and its field staff."""
    if not ctx.can("ticket.assign"):
        ctx.require("ticket.view")
    d = (await departments(db, ctx.tenant_id)).get(department_code.upper())
    if d is None:
        raise not_found("That department was not found.")
    team = [u for u in dict.fromkeys([d.officer_username, *loads(d.field_usernames_json, [])]) if u]
    names = await people(db, team)
    return [{"username": u, "name": short_name(names.get(u)) or u, "isOfficer": u == d.officer_username} for u in team]


# ------------------------------------------------------------------------------------------------
# Mobile number check by one-time code (GRV-G02)
# ------------------------------------------------------------------------------------------------

def _hash(tenant_id: str, mobile: str, code: str) -> str:
    return hashlib.sha256(f"{tenant_id}:{mobile}:{code}".encode()).hexdigest()


@router.post("/verify/send")
async def send_code(payload: OtpSend, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("ticket.create")
    rule = await get_setting(db, ctx.tenant_id, "otp")
    hour_ago = utcnow() - datetime.timedelta(hours=1)
    sent = await db.scalar(select(func.count()).select_from(GrvOtp).where(GrvOtp.tenant_id == ctx.tenant_id, GrvOtp.mobile == payload.mobile,
                                                                          GrvOtp.created_at >= hour_ago)) or 0
    if sent >= int(rule.get("maxPerHour", 5)):
        raise bad_request("Too many codes were sent to this number in the last hour. Try again later.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    minutes = int(rule.get("minutes", 10))
    db.add(GrvOtp(tenant_id=ctx.tenant_id, mobile=payload.mobile, code_hash=_hash(ctx.tenant_id, payload.mobile, code),
                  expires_at=utcnow() + datetime.timedelta(minutes=minutes)))
    # the stand-in sender logs that a code went out, never the code itself
    await notify(db, ctx.tenant_id, recipient=payload.mobile, template="OTP", channel="SMS",
                 message_en=f"One-time code for a complaint to the city, valid {minutes} minutes (code not stored)",
                 message_te=f"ఫిర్యాదు కోసం వన్-టైమ్ కోడ్, {minutes} నిమిషాలు చెల్లుతుంది")
    await db.commit()
    reply = {"sent": True, "expiresInMinutes": minutes}
    if app_settings.ENVIRONMENT == "development":
        reply["devCode"] = code  # no SMS gateway yet: shown on screen in development only
    return reply


@router.post("/verify/check")
async def check_code(payload: OtpCheck, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("ticket.create")
    rule = await get_setting(db, ctx.tenant_id, "otp")
    otp = await db.scalar(select(GrvOtp).where(GrvOtp.tenant_id == ctx.tenant_id, GrvOtp.mobile == payload.mobile,
                                               GrvOtp.verified_at.is_(None)).order_by(GrvOtp.created_at.desc()).limit(1).with_for_update())
    if otp is None or utcnow() > otp.expires_at:
        raise bad_request("The code has expired. Send a new one.")
    if otp.attempts >= int(rule.get("maxAttempts", 5)):
        raise bad_request("Too many wrong tries. Send a new code.")
    if not secrets.compare_digest(otp.code_hash, _hash(ctx.tenant_id, payload.mobile, payload.code.strip())):
        otp.attempts += 1
        await db.commit()
        raise bad_request("That code is not right. Check the SMS and try again.")
    otp.verified_at, otp.token = utcnow(), secrets.token_hex(16)
    await db.commit()
    return {"verificationToken": otp.token, "mobile": payload.mobile}


# ------------------------------------------------------------------------------------------------
# Photos and the message log
# ------------------------------------------------------------------------------------------------

@router.post("/uploads", status_code=201)
async def upload(file: UploadFile = File(...), ctx: GrvContext = Depends(grv_context)):
    if not (ctx.can("rti.view") or ctx.can("rti.apply")):
        ctx.require("ticket.create")
    ext = ALLOWED_TYPES.get((file.content_type or "").lower())
    if not ext:
        raise bad_request("Only JPG, PNG or WEBP photos, or PDF documents, can be added.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise bad_request("The file is larger than 5 MB. Send a smaller photo.")
    if not data:
        raise bad_request("The file is empty.")
    ref = f"{uuid.uuid4().hex}.{ext}"
    folder = STORAGE_DIR / ctx.tenant_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ref).write_bytes(data)
    return {"ref": ref, "sizeBytes": len(data), "contentType": file.content_type}


@router.get("/uploads/{ref}")
async def get_upload(ref: str, ctx: GrvContext = Depends(grv_context)):
    if not REF_PATTERN.match(ref):
        raise not_found("File not found.")
    path = STORAGE_DIR / ctx.tenant_id / ref
    if not path.is_file():
        raise not_found("File not found.")
    media = {v: k for k, v in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]]
    return FileResponse(path, media_type=media)


@router.get("/notifications")
async def message_log(search: Optional[str] = Query(None), channel: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                      limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("log.view")
    stmt = select(GrvNotification).where(GrvNotification.tenant_id == ctx.tenant_id)
    if channel:
        stmt = stmt.where(GrvNotification.channel == channel.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(GrvNotification.ticket_no.ilike(like), GrvNotification.recipient.ilike(like),
                              GrvNotification.message_en.ilike(like), GrvNotification.template.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = (await db.execute(stmt.order_by(GrvNotification.created_at.desc()).offset(skip).limit(limit))).scalars().all()
    return page([{"id": n.id, "channel": n.channel, "recipient": n.recipient, "template": n.template, "ticketNo": n.ticket_no,
                  "messageEn": n.message_en, "messageTe": n.message_te, "status": n.status, "createdAt": n.created_at} for n in rows],
                total, skip, limit)

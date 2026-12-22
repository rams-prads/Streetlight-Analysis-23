"""
Things with a QR code on them (SRS GRV-FR-007): street lights, bins, toilets, taps, parks. A scanned code gives the place and what can go
wrong with that sort of thing, so the citizen neither describes where it is nor picks from the whole list. Complaints about the same
thing are found by its code, not guessed from distance and words. The modules that will own each sort of asset can fill this register.
"""
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvAsset, GrvAssetType, GrvTicket, GrvTicketAsset
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import AssetIn, AssetTypeCreate, AssetTypeIn
from .common import (
    OPEN_STATES, GrvContext, bad_request, categories, conflict, dumps, forbidden, grv_context, loads, next_number, not_found, page, ward_at,
    ward_maps,
)

router = APIRouter(prefix="/assets")


# ------------------------------------------------------------------------------------------------
# Used when a complaint is filed or shown
# ------------------------------------------------------------------------------------------------

async def asset_types(db: AsyncSession, tenant_id: str) -> Dict[str, GrvAssetType]:
    rows = (await db.execute(select(GrvAssetType).where(GrvAssetType.tenant_id == tenant_id)
                             .order_by(GrvAssetType.sort_order, GrvAssetType.name_en))).scalars().all()
    return {t.code: t for t in rows}


async def find_asset(db: AsyncSession, tenant_id: str, code: str) -> GrvAsset:
    a = await db.scalar(select(GrvAsset).where(GrvAsset.tenant_id == tenant_id, GrvAsset.code == code.strip().upper()))
    if a is None:
        raise not_found(f"The code {code.strip().upper()[:40]} is not in this city's list. Check it, or report the problem without it.")
    if not a.is_active:
        raise bad_request(f"{a.name} is no longer in use. Report the problem without its code.")
    return a


async def on_asset(db: AsyncSession, tenant_id: str, asset_id: str, *, category_code: Optional[str] = None, since=None) -> List[GrvTicket]:
    """Complaints about this very thing that are still open, newest first."""
    stmt = select(GrvTicket).join(GrvTicketAsset, GrvTicketAsset.ticket_id == GrvTicket.id).where(
        GrvTicket.tenant_id == tenant_id, GrvTicketAsset.asset_id == asset_id, GrvTicket.status.in_(OPEN_STATES + ("RESOLVED",)))
    if category_code:
        stmt = stmt.where(GrvTicket.category_code == category_code)
    if since is not None:
        stmt = stmt.where(GrvTicket.created_at >= since)
    return list((await db.execute(stmt.order_by(GrvTicket.created_at.desc()).limit(20))).scalars().all())


async def add_assets(db: AsyncSession, tenant_id: str, tickets: List[GrvTicket], items: List[Dict]) -> None:
    """Adds the scanned thing to complaints on their way to a screen."""
    found = {}
    if tickets:
        rows = await db.execute(select(GrvTicketAsset.ticket_id, GrvAsset).join(GrvAsset, GrvAsset.id == GrvTicketAsset.asset_id)
                                .where(GrvTicketAsset.ticket_id.in_([t.id for t in tickets])))
        found = {tid: a for tid, a in rows.all()}
    for t, item in zip(tickets, items):
        a = found.get(t.id)
        item.update({"assetCode": a.code if a else None, "assetName": a.name if a else None})


# ------------------------------------------------------------------------------------------------
# The register
# ------------------------------------------------------------------------------------------------

def type_dict(t: GrvAssetType) -> Dict[str, Any]:
    return {"code": t.code, "nameEn": t.name_en, "nameTe": t.name_te, "icon": t.icon, "prefix": t.prefix,
            "categoryCodes": loads(t.categories_json, []), "isActive": t.is_active}


async def _describe(db: AsyncSession, tenant_id: str, rows: List[GrvAsset]) -> List[Dict]:
    types, wards = await asset_types(db, tenant_id), await ward_maps(db, tenant_id)
    ids = [a.id for a in rows]
    counts: Dict[str, Dict[str, int]] = {}
    if ids:
        for asset_id, status, n in (await db.execute(
                select(GrvTicketAsset.asset_id, GrvTicket.status, func.count()).join(GrvTicket, GrvTicket.id == GrvTicketAsset.ticket_id)
                .where(GrvTicketAsset.asset_id.in_(ids)).group_by(GrvTicketAsset.asset_id, GrvTicket.status))).all():
            c = counts.setdefault(asset_id, {"open": 0, "all": 0})
            c["all"] += n
            c["open"] += n if status in OPEN_STATES else 0
    out = []
    for a in rows:
        t, w, c = types.get(a.type_code), wards.get(a.ward_id or "", {}), counts.get(a.id, {})
        out.append({"id": a.id, "code": a.code, "name": a.name, "typeCode": a.type_code, "typeEn": t.name_en if t else a.type_code,
                    "typeTe": t.name_te if t else None, "icon": t.icon if t else None, "wardId": a.ward_id, "wardNumber": w.get("wardNumber"),
                    "wardName": w.get("wardName"), "address": a.address, "latitude": a.latitude, "longitude": a.longitude,
                    "isActive": a.is_active, "openComplaints": c.get("open", 0), "allComplaints": c.get("all", 0)})
    return out


async def _may_keep(db: AsyncSession, ctx: GrvContext, t: GrvAssetType) -> None:
    """The grievance cell keeps every asset; an officer keeps the sorts their own department is called out for."""
    ctx.require("asset.manage")
    cats = await categories(db, ctx.tenant_id)
    if not any(ctx.manages(cats[c].department_code) for c in loads(t.categories_json, []) if c in cats) and not ctx.can("settings.manage"):
        raise forbidden("Your department does not look after this sort of thing.")


@router.get("")
async def list_assets(search: Optional[str] = Query(None), type_code: Optional[str] = Query(None, alias="typeCode"),
                      ward_id: Optional[str] = Query(None, alias="wardId"), state: Optional[str] = Query(None, description="active, retired or complaints"),
                      skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("ticket.view")
    stmt = select(GrvAsset).where(GrvAsset.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(GrvAsset.code.ilike(like), GrvAsset.name.ilike(like), GrvAsset.address.ilike(like)))
    if type_code:
        stmt = stmt.where(GrvAsset.type_code == type_code.upper())
    if ward_id:
        stmt = stmt.where(GrvAsset.ward_id == ward_id)
    if state == "complaints":
        stmt = stmt.where(GrvAsset.id.in_(select(GrvTicketAsset.asset_id).join(GrvTicket, GrvTicket.id == GrvTicketAsset.ticket_id)
                                          .where(GrvTicket.tenant_id == ctx.tenant_id, GrvTicket.status.in_(OPEN_STATES))))
    elif state in ("active", "retired"):
        stmt = stmt.where(GrvAsset.is_active.is_(state == "active"))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (await db.execute(stmt.order_by(GrvAsset.code).offset(skip).limit(limit))).scalars().all()
    return page(await _describe(db, ctx.tenant_id, list(rows)), total, skip, limit)


@router.get("/types")
async def list_types(ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("ticket.view")
    return [type_dict(t) for t in (await asset_types(db, ctx.tenant_id)).values()]


@router.get("/scan/{code}")
async def scan(code: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    """What a scanned code stands for: the thing, its place, what can be reported about it, and what is already known. No one's details."""
    ctx.require("ticket.create")
    a = await find_asset(db, ctx.tenant_id, code)
    t = (await asset_types(db, ctx.tenant_id)).get(a.type_code)
    cats = await categories(db, ctx.tenant_id)
    data = (await _describe(db, ctx.tenant_id, [a]))[0]
    data["categoryCodes"] = [c for c in loads(t.categories_json, []) if c in cats and cats[c].is_active] if t else []
    data["known"] = [{"ticketNo": k.ticket_no, "status": k.status, "categoryCode": k.category_code, "categoryEn": cats[k.category_code].name_en,
                      "categoryTe": cats[k.category_code].name_te, "createdAt": k.created_at, "slaDueAt": k.sla_due_at}
                     for k in (await on_asset(db, ctx.tenant_id, a.id))[:5] if k.category_code in cats]
    return data


async def _fill(db: AsyncSession, ctx: GrvContext, a: GrvAsset, p: AssetIn) -> None:
    ward_id = p.ward_id
    if ward_id:
        if not await db.scalar(select(Ward.id).where(Ward.id == ward_id, Ward.tenant_id == ctx.tenant_id)):
            raise bad_request("That ward was not found. Choose it from the list.")
    elif p.latitude is not None and p.longitude is not None:
        ward_id, _ = await ward_at(db, ctx.tenant_id, p.latitude, p.longitude)
    if not ward_id:
        raise bad_request("Mark the place on the map, or choose the ward.")
    if (p.latitude is None) != (p.longitude is None):
        raise bad_request("Mark the place on the map again.")
    a.name, a.ward_id, a.address, a.latitude, a.longitude = p.name, ward_id, p.address, p.latitude, p.longitude
    a.is_active, a.updated_by = p.is_active, ctx.username


@router.post("", status_code=201)
async def add_asset(payload: AssetIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    t = (await asset_types(db, ctx.tenant_id)).get((payload.type_code or "").upper())
    if t is None or not t.is_active:
        raise bad_request("Choose what sort of thing it is.")
    await _may_keep(db, ctx, t)
    a = GrvAsset(tenant_id=ctx.tenant_id, type_code=t.code, code=f"{t.prefix}-{await next_number(db, ctx.tenant_id, 'asset.' + t.prefix):05d}")
    await _fill(db, ctx, a, payload)
    db.add(a)
    await db.commit()
    return (await _describe(db, ctx.tenant_id, [a]))[0]


@router.put("/{asset_id}")
async def save_asset(asset_id: str, payload: AssetIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    """The code and the sort stay: a label may already be on the thing."""
    a = await db.scalar(select(GrvAsset).where(GrvAsset.tenant_id == ctx.tenant_id, GrvAsset.id == asset_id).with_for_update())
    if a is None:
        raise not_found("It was not found in the list.")
    t = (await asset_types(db, ctx.tenant_id)).get(a.type_code)
    if t is None:
        raise not_found("Its sort was not found.")
    await _may_keep(db, ctx, t)
    await _fill(db, ctx, a, payload)
    await db.commit()
    return (await _describe(db, ctx.tenant_id, [a]))[0]


async def _check_categories(db: AsyncSession, ctx: GrvContext, codes: Iterable[str]) -> List[str]:
    cats, wanted = await categories(db, ctx.tenant_id), list(dict.fromkeys(c.strip().upper() for c in codes if c and c.strip()))
    if not wanted or any(c not in cats for c in wanted):
        raise bad_request("Choose at least one kind of complaint from the list.")
    return wanted


@router.post("/types", status_code=201)
async def add_type(payload: AssetTypeCreate, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    types, prefix = await asset_types(db, ctx.tenant_id), payload.prefix.strip().upper()
    if prefix in types or any(t.prefix == prefix for t in types.values()):
        raise conflict(f"Codes that start with {prefix} are already used.")
    if any(t.name_en.lower() == payload.name_en.lower() for t in types.values()):
        raise conflict("There is already one with that name.")
    # the letters on the label name the sort for good
    t = GrvAssetType(tenant_id=ctx.tenant_id, code=prefix, prefix=prefix, sort_order=len(types), icon="ri-qr-code-line")
    await _fill_type(db, ctx, t, payload)
    db.add(t)
    await db.commit()
    return type_dict(t)


@router.put("/types/{code}")
async def save_type(code: str, payload: AssetTypeIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("settings.manage")
    t = (await asset_types(db, ctx.tenant_id)).get(code.upper())
    if t is None:
        raise not_found("That sort was not found.")
    await _fill_type(db, ctx, t, payload)
    await db.commit()
    return type_dict(t)


async def _fill_type(db: AsyncSession, ctx: GrvContext, t: GrvAssetType, p: AssetTypeIn) -> None:
    t.name_en, t.name_te, t.is_active, t.updated_by = p.name_en, p.name_te or p.name_en, p.is_active, ctx.username
    t.categories_json = dumps(await _check_categories(db, ctx, p.category_codes))

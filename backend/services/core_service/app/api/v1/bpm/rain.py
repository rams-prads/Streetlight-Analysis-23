"""
Rainwater harvesting (SRS BPM-FR-020): the engineer's design is checked against the roof and the rain, the structure is measured where it stands, and a
certificate with a QR code is needed before anybody moves in. A building that already stands can add one too. Certificates are looked at again before every
monsoon. Property Tax hears of each one for its rebate or penalty, and Water shows it on the connection.
"""
import datetime
import json
import secrets
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, local_day, not_found, page, paginate, today, utcnow
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmRain
from app.db.ptx_models import PtxProperty
from app.db.session import get_read_db, get_write_db
from app.schemas.auth import CamelModel

from .files import keep_file, need_files
from .more import loads, more_of
from .people import BUILDERS, need_pro
from .rules import Ctx, add_event, bpm_ctx, get_app, need_visitor, next_number, on_site, settings_of, tell_all
from .site import rain_holds_m3, rain_need_m3, rain_needed, rain_recharge_m3, rain_view, season_start
from .visits import SpotIn, apart, how_far, record_visit

router = APIRouter()


class PartIn(CamelModel):
    kind: str = Field(max_length=10)
    count: int = Field(1, ge=1, le=200)
    across_m: float = Field(gt=0, le=50)
    wide_m: Optional[float] = Field(None, gt=0, le=50)
    deep_m: float = Field(gt=0, le=100)


class DesignIn(CamelModel):
    parts: List[PartIn] = Field(min_length=1, max_length=20)
    first_flush: bool
    engineer_licence: str = Field(min_length=3, max_length=60)
    engineer_name: Optional[str] = Field(None, max_length=150)  # used only by a city that keeps no register


class StandingIn(DesignIn):
    """A structure for a building that stands already."""
    upin: Optional[str] = Field(None, max_length=30)
    owner_name: str = Field(min_length=2, max_length=150)
    owner_mobile: Optional[str] = Field(None, pattern=r"^[6-9]\d{9}$")
    address: str = Field(min_length=5, max_length=400)
    ward_no: Optional[int] = None
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    roof_sqm: float = Field(gt=0, le=1_000_000)


class LookIn(CamelModel):
    parts: List[PartIn] = Field(min_length=1, max_length=20)  # as measured
    first_flush: bool
    works: bool  # clean, connected to the roof and taking water
    spot: Optional[SpotIn] = None
    photos: List[str] = Field(default_factory=list, max_length=10)
    remark: Optional[str] = Field(None, max_length=500)


class SeasonIn(CamelModel):
    works: bool
    photos: List[str] = Field(default_factory=list, max_length=10)
    remark: Optional[str] = Field(None, max_length=500)


def _parts(s: Dict[str, Any], rows: List[PartIn]) -> List[Dict[str, Any]]:
    kinds = {k["code"]: k for k in s["rain"]["kinds"]}
    if any(p.kind not in kinds for p in rows):
        raise bad_request("One of the structures is of a kind the city does not list.")
    return [{"kind": p.kind, "count": p.count, "acrossM": p.across_m, "wideM": None if kinds[p.kind].get("round") else p.wide_m or p.across_m, "deepM": p.deep_m} for p in rows]


async def _number(db: AsyncSession, tenant_id: str) -> str:
    return f"{tenant_id}-RWH-{await next_number(db, tenant_id, 'rain'):07d}"


async def _design(db: AsyncSession, ctx: Ctx, s: Dict[str, Any], r: BpmRain, p: DesignIn, roof: float) -> None:
    parts = _parts(s, p.parts)
    need, holds = rain_need_m3(s, roof), rain_holds_m3(s, parts)
    if holds + 0.05 < need:
        raise bad_request(f"This design holds {holds:g} cubic metres and a roof of {roof:g} sq m needs {need:g}. Add a structure or make one bigger.")
    if not p.first_flush:
        raise bad_request("The design needs a first-flush device, which keeps the first dirty rain off the roof out of the ground.")
    r.engineer_licence, r.engineer_name = await need_pro(db, ctx.tenant_id, p.engineer_licence, BUILDERS, p.engineer_name)
    r.roof_sqm, r.need_m3, r.holds_m3, r.recharge_m3 = roof, need, holds, rain_recharge_m3(s, roof)
    r.parts_json, r.first_flush = json.dumps(parts), p.first_flush


# ------------------------------------------------------------------------------------------------
# With a building permit
# ------------------------------------------------------------------------------------------------

@router.post("/applications/{no}/rain")
async def send_design(no: str, p: DesignIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """The engineer's design. It can be sent again until the structure has its certificate."""
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    if x.detail is None or not rain_needed(s, a.built_up_sqm, x.detail.ground_water_m3) or a.status in ("OC_ISSUED", "REJECTED", "REVOKED") or (x.rain is not None and x.rain.state == "CERTIFIED"):
        raise conflict("The structure already has its certificate." if x.rain is not None and x.rain.state == "CERTIFIED" else "No rainwater design is waited for on this application.")
    r = x.rain or BpmRain(tenant_id=ctx.tenant_id, rain_no=await _number(db, ctx.tenant_id), app_no=no, asked_at=utcnow(), state="DESIGN")
    r.owner_name, r.owner_mobile, r.username, r.address, r.ward_no, r.lat, r.lng = a.applicant_name, a.applicant_mobile, a.applicant_username, a.address, a.ward_no, a.lat, a.lng
    await _design(db, ctx, s, r, p, a.ground_cover_sqm)
    db.add(r)
    add_event(a, ctx.name, "RAIN_DESIGN", f"Rainwater design by {r.engineer_name}: holds {r.holds_m3:g} cubic metres, {r.need_m3:g} needed")
    await db.commit()
    return await tell_all(db, a, s, ctx)


def ask_inspection(r: Optional[BpmRain], s: Dict[str, Any]) -> bool:
    """The structure is ready to be looked at. True when that is new."""
    if r is None or r.state not in ("DESIGN", "FIX", "STOPPED"):
        return False
    r.state, r.asked_at = "ASKED", utcnow()
    r.due_at = r.asked_at + datetime.timedelta(days=int(s["rain"]["inspectDays"]))
    return True


@router.post("/applications/{no}/rain/ready")
async def ready(no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    r = (await more_of(db, ctx.tenant_id, [no]))[no].rain
    if a.status != "CONSTRUCTION" or not ask_inspection(r, s):
        raise conflict("Send the design first." if r is None else "Work has not started on this permit." if a.status != "CONSTRUCTION" else "The structure is already waiting for its inspection, or has its certificate.")
    add_event(a, ctx.name, "RAIN_READY", f"Rainwater structure is ready. To be inspected by {r.due_at:%d %b %Y}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


async def _look(db: AsyncSession, ctx: Ctx, s: Dict[str, Any], r: BpmRain, p: LookIn, photos: List[str], away: Optional[float]) -> bool:
    """What was found where the structure stands, and its certificate when all is well."""
    parts, remark, now = _parts(s, p.parts), (p.remark or "").strip() or None, utcnow()
    holds = rain_holds_m3(s, parts)
    r.built_json, r.inspected_at, r.inspected_by, r.away_m, r.photos_json = json.dumps(parts), now, ctx.name, away, json.dumps(photos)
    wrong = [f"it holds {holds:g} cubic metres and {r.need_m3:g} are needed"] if holds + 0.05 < r.need_m3 else []
    wrong += [] if p.first_flush else ["there is no first-flush device"]
    if not p.works:
        if remark is None:
            raise bad_request("Write what does not work.")
        wrong.append("it does not work yet")
    if wrong:
        said = "; ".join(wrong)
        r.state, r.remark = "FIX", (said[0].upper() + said[1:] + (f". {remark}" if remark else ""))[:500]
        return False
    r.state, r.remark, r.holds_m3, r.first_flush = "CERTIFIED", remark, holds, True
    r.certificate_no = f"{ctx.tenant_id}/RWH/{now:%Y}/{await next_number(db, ctx.tenant_id, 'rain-certificate'):05d}"
    r.verify_code, r.issued_at, r.season_on = secrets.token_hex(5).upper(), now, now.date()
    r.valid_to = now.date() + datetime.timedelta(days=365 * int(s["rain"]["validYears"]))
    return True


@router.post("/applications/{no}/rain/inspect")
async def inspect_with_permit(no: str, p: LookIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_visitor(ctx)
    a, s = await get_app(db, ctx, no, lock=True, visit=True), await settings_of(db, ctx.tenant_id)
    x = (await more_of(db, ctx.tenant_id, [no]))[no]
    r = x.rain
    if a.status != "CONSTRUCTION" or r is None or r.state not in ("DESIGN", "ASKED", "FIX"):
        raise conflict("No rainwater structure is waiting for an inspection.")
    r.need_m3, r.roof_sqm, r.recharge_m3 = rain_need_m3(s, a.ground_cover_sqm), a.ground_cover_sqm, rain_recharge_m3(s, a.ground_cover_sqm)  # the plan may have been revised since
    v, far = await record_visit(db, ctx, a, s, x, "RAIN", p.spot, p.photos, ref=r.rain_no)
    if far:
        raise bad_request(f"You are {apart(v.away_m)} from the plot. A structure can only be certified where it stands.")
    ok = await _look(db, ctx, s, r, p, p.photos, v.away_m if v is not None else None)
    add_event(a, ctx.name, "RAIN_CERTIFIED" if ok else "RAIN_CHECKED", f"Rainwater structure certified, {r.certificate_no}: holds {r.holds_m3:g} cubic metres" if ok else f"Rainwater structure not in order: {r.remark}")
    await db.commit()
    return await tell_all(db, a, s, ctx)


# ------------------------------------------------------------------------------------------------
# The register, and buildings that stand already
# ------------------------------------------------------------------------------------------------

async def _one(db: AsyncSession, ctx: Ctx, rain_no: str, lock: bool = False) -> BpmRain:
    stmt = select(BpmRain).where(BpmRain.tenant_id == ctx.tenant_id, BpmRain.rain_no == rain_no)
    r = await db.scalar(stmt.with_for_update() if lock else stmt)
    if r is None or not (ctx.sees or r.username == ctx.username):
        raise not_found("No such rainwater structure.")
    return r


def _can(ctx: Ctx, r: BpmRain, s: Dict[str, Any]) -> Dict[str, bool]:
    alone = r.app_no is None
    look = on_site(ctx, r.username)
    return {"inspect": look and (r.state == "STOPPED" or (alone and r.state in ("ASKED", "FIX"))), "ask": alone and not ctx.staff and r.username == ctx.username and r.state in ("FIX", "STOPPED"),
            "season": look and r.state == "CERTIFIED" and (r.season_on or local_day(r.issued_at)) < season_start(s, today())}


@router.get("/rain")
async def register(search: Optional[str] = Query(None), state: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """The city's rainwater structures. A citizen sees their own."""
    R, s, day = BpmRain, await settings_of(db, ctx.tenant_id), today()
    base = select(R).where(R.tenant_id == ctx.tenant_id)
    if not ctx.sees:
        base = base.where(R.username == ctx.username)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (R.rain_no, R.app_no, R.upin, R.owner_name, R.address, R.certificate_no)]))
    season = season_start(s, day)
    good = and_(R.state == "CERTIFIED", R.valid_to >= day)
    views = {"ASKED": R.state == "ASKED", "FIX": R.state == "FIX", "CERTIFIED": good, "CHECK": and_(R.state == "CERTIFIED", R.season_on < season), "STOPPED": or_(R.state == "STOPPED", and_(R.state == "CERTIFIED", R.valid_to < day)), "DESIGN": R.state == "DESIGN"}
    counts = {k: (await paginate(db, base.where(v), 0, 1))[1] for k, v in views.items()}
    rows, total = await paginate(db, base.where(views[state]).order_by(R.due_at if state == "ASKED" else R.asked_at.desc()) if state in views else base.order_by(R.asked_at.desc()), skip, limit)
    recharge = await db.scalar(select(func.coalesce(func.sum(R.recharge_m3), 0)).where(R.tenant_id == ctx.tenant_id, good))
    return {**page([{**rain_view(r, s, ctx.sees), "can": _can(ctx, r, s)} for r, in rows], total, skip, limit), "counts": counts, "rechargeM3": round(float(recharge), 1), "seasonFrom": season}


@router.get("/rain/{rain_no}")
async def one(rain_no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    r, s = await _one(db, ctx, rain_no), await settings_of(db, ctx.tenant_id)
    return {**rain_view(r, s, ctx.sees), "can": _can(ctx, r, s)}


@router.post("/rain/preview")
async def size(p: DesignIn, roof_sqm: float = Query(..., alias="roofSqm", gt=0, le=1_000_000), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """What a design holds against what a roof needs, while it is being typed."""
    s = await settings_of(db, ctx.tenant_id)
    holds, need = rain_holds_m3(s, _parts(s, p.parts)), rain_need_m3(s, roof_sqm)
    return {"holdsM3": holds, "needM3": need, "rechargeM3": rain_recharge_m3(s, roof_sqm), "ok": holds + 0.05 >= need and p.first_flush}


@router.post("/rain", status_code=201)
async def add_standing(p: StandingIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """A structure added to a building that stands already. An inspection follows within the city's days."""
    s, upin = await settings_of(db, ctx.tenant_id), (p.upin or "").strip().upper() or None
    if upin is not None:
        if await db.scalar(select(PtxProperty.id).where(PtxProperty.tenant_id == ctx.tenant_id, func.upper(PtxProperty.upin) == upin, PtxProperty.status == "ACTIVE")) is None:
            raise bad_request(f"Property {upin} was not found. Check the number, or leave it empty.")
        had = await db.scalar(select(BpmRain).where(BpmRain.tenant_id == ctx.tenant_id, BpmRain.upin == upin).limit(1))
        if had is not None:
            raise conflict(f"This property already has a rainwater structure on record, {had.rain_no}.")
    r = BpmRain(tenant_id=ctx.tenant_id, rain_no=await _number(db, ctx.tenant_id), upin=upin, owner_name=p.owner_name.strip(), owner_mobile=p.owner_mobile, username=None if ctx.sees else ctx.username, address=p.address.strip(),
                ward_no=p.ward_no, lat=p.lat, lng=p.lng, asked_at=utcnow(), state="DESIGN")
    await _design(db, ctx, s, r, p, p.roof_sqm)
    ask_inspection(r, s)
    db.add(r)
    await db.commit()
    return {**rain_view(r, s, ctx.sees), "can": _can(ctx, r, s)}


@router.post("/rain/{rain_no}/files", status_code=201)
async def upload(rain_no: str, file: UploadFile = File(...), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    return await keep_file(db, ctx, (await _one(db, ctx, rain_no)).rain_no, file)


@router.post("/rain/{rain_no}/ready")
async def ask_again(rain_no: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    r, s = await _one(db, ctx, rain_no, True), await settings_of(db, ctx.tenant_id)
    if not _can(ctx, r, s)["ask"] or not ask_inspection(r, s):
        raise conflict("This structure is not waiting to be put right.")
    await db.commit()
    return {**rain_view(r, s, ctx.sees), "can": _can(ctx, r, s)}


@router.post("/rain/{rain_no}/inspect")
async def inspect_standing(rain_no: str, p: LookIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    need_visitor(ctx)
    r, s = await _one(db, ctx, rain_no, True), await settings_of(db, ctx.tenant_id)
    if not _can(ctx, r, s)["inspect"]:
        raise conflict("This structure is inspected with its building." if r.app_no and r.state != "CERTIFIED" else "This structure is not waiting for an inspection.")
    place = (r.lng, r.lat) if r.lat is not None and r.lng is not None else None
    if place is not None and p.spot is None:
        raise bad_request("Your position is missing. Turn on location at the building and try again.")
    if not p.photos:
        raise bad_request("Take at least one photo of the structure.")
    away, far = how_far(s, place, p.spot)
    if far:
        raise bad_request(f"You are {apart(away)} from the building. A structure can only be certified where it stands.")
    await _look(db, ctx, s, r, p, await need_files(db, ctx.tenant_id, r.rain_no, p.photos), away)
    await db.commit()
    await tell_property_tax(db, ctx.tenant_id)
    return {**rain_view(r, s, True), "can": _can(ctx, r, s)}


@router.post("/rain/{rain_no}/season")
async def season_check(rain_no: str, p: SeasonIn, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """The look before the monsoon. A structure that is blocked or broken loses its certificate until it is put right."""
    need_visitor(ctx)
    r, s = await _one(db, ctx, rain_no, True), await settings_of(db, ctx.tenant_id)
    if not _can(ctx, r, s)["season"]:
        raise conflict("This structure was already checked for this monsoon." if r.state == "CERTIFIED" else "Only a certified structure is checked before the monsoon.")
    remark = (p.remark or "").strip() or None
    if not p.works and remark is None:
        raise bad_request("Write what is wrong with it.")
    photos = await need_files(db, ctx.tenant_id, r.rain_no, p.photos)
    if photos:
        r.photos_json = json.dumps((loads(r.photos_json, []) + photos)[-10:])
    r.season_on, r.remark = today(), remark
    if not p.works:
        r.state = "STOPPED"
    await db.commit()
    await tell_property_tax(db, ctx.tenant_id)
    return {**rain_view(r, s, True), "can": _can(ctx, r, s)}


# ------------------------------------------------------------------------------------------------
# Other modules
# ------------------------------------------------------------------------------------------------

async def tell_property_tax(db: AsyncSession, tenant_id: str) -> int:
    """Run by the background job and after each inspection: every certificate, and every one that ended, reaches the tax register once. A new building is
    found by its permit, once Property Tax has given it a number."""
    from app.api.v1.ptx.common import PtxContext
    from app.api.v1.ptx.concessions import set_rainwater
    R, day, told = BpmRain, today(), 0
    good = and_(R.state == "CERTIFIED", R.valid_to >= day)
    ended = or_(R.state.in_(("STOPPED", "FIX", "ASKED")), and_(R.state == "CERTIFIED", R.valid_to < day))
    ids = (await db.execute(select(R.id).where(R.tenant_id == tenant_id, or_(and_(good, or_(R.tax_told.is_(None), R.tax_told != "CERTIFIED")), and_(R.tax_told == "CERTIFIED", ended))))).scalars().all()
    for id_ in ids:
        r = await db.scalar(select(R).where(R.id == id_).with_for_update())
        want = "CERTIFIED" if r.state == "CERTIFIED" and r.valid_to >= day else "MISSING"
        if r.tax_told == want:
            continue
        prop = None
        if r.upin:
            prop = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == tenant_id, PtxProperty.upin == r.upin, PtxProperty.status == "ACTIVE"))
        elif r.app_no:
            prop = await db.scalar(select(PtxProperty).join(BpmApplication, and_(BpmApplication.tenant_id == PtxProperty.tenant_id, BpmApplication.permit_no == PtxProperty.building_permission_no)).where(
                PtxProperty.tenant_id == tenant_id, BpmApplication.app_no == r.app_no, PtxProperty.status == "ACTIVE").order_by(PtxProperty.created_at).limit(1))
        if prop is None:
            continue
        robot = PtxContext(tenant_id=tenant_id, sub_tenant_id=prop.sub_tenant_id, user={}, username="building-permission-link", roles={"super_admin"}, ip=None)
        upin = prop.upin
        try:
            async with db.begin_nested():
                await set_rainwater(db, robot, prop, want, r.certificate_no, r.valid_to if want == "CERTIFIED" else None, r.remark if want == "MISSING" else f"Certified by {r.inspected_by}", "BPM")
            r = await db.scalar(select(R).where(R.id == id_))
            r.upin, r.tax_told, r.tax_note = upin, want, None
            told += 1
        except Exception as exc:  # the tax register is not ready for it: the certificate stands, and the next run tries again
            detail = getattr(exc, "detail", None)
            if detail is None:
                raise
            r = await db.scalar(select(R).where(R.id == id_))
            r.upin, r.tax_note = upin, f"Property Tax could not take it yet: {detail}"[:300]
        await db.commit()
    return told


async def rain_of(db: AsyncSession, tenant_id: str, upin: Optional[str]) -> Optional[Dict[str, Any]]:
    """The rainwater structure of a property, for Water's connection page."""
    if not upin:
        return None
    r = await db.scalar(select(BpmRain).where(BpmRain.tenant_id == tenant_id, BpmRain.upin == upin).order_by(BpmRain.asked_at.desc()).limit(1))
    if r is None:
        return None
    ok = r.state == "CERTIFIED" and r.valid_to >= today()
    return {"certificateNo": r.certificate_no, "validTo": r.valid_to, "holdsM3": r.holds_m3, "rechargeM3": r.recharge_m3, "ok": ok, "state": r.state, "checkedOn": r.season_on}

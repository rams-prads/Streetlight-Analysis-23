"""
Street vending (TRL-T22 to T26), under the Street Vendors (Protection of Livelihood and Regulation of Street Vending) Act, 2014.

The survey counts the city's vendors once every five years; the Town Vending Committee sets the zones (free to vend,
restricted, or no vending) and their spots and hours; where vendors outnumber a restricted zone's free spots, the spots go by a
lottery whose seed is kept, with spots kept for women, SC and ST vendors and vendors with a disability; each vendor with a
spot holds a certificate of vending and an ID card with a code anyone can check. Food trucks, gas carts and night markets are
licensed for a place and hours, with a gas and fire check every six weeks. In the street, officers and inspectors warn, fine
or seize goods; fines are paid at the licensing counter and posted to Finance, goods that spoil go back the same day, and a
vendor can appeal to the grievance and dispute committee. Moves between zones follow a decision and 30 days' notice.
"""
import datetime
import secrets
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.ptx_calc import document_code
from app.core.trl_calc import add_months, add_working_days, draw_spots, kept_spots, licence_year_of, vending_cap
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import (TrlLedger, TrlMobileUnit, TrlPlace, TrlReceipt, TrlRelocation, TrlTvcDecision, TrlTvcMember, TrlVendAction,
                               TrlVendDispute, TrlVendLottery, TrlVendor, TrlVendZone)
from app.schemas.trl import FinePayIn, GasCheckIn, MovedIn, VendActionIn, ZoneChangeIn

from . import places, vend_geo
from .common import TrlContext, account_head, audit, get_setting, new_receipt_no, next_number, person_name, trl_context
from .vend_geo import KIND_TEXT

router = APIRouter()

VENDOR_KIND = {"STATIONARY": "At a fixed spot", "MOBILE": "Moving, with a cart or basket", "TIME_SHARED": "Sharing a spot by the hour"}
STATUS_TEXT = {"CERTIFIED": "Certified", "WAITING": "Waiting for a spot", "NOT_ELIGIBLE": "Not eligible", "CANCELLED": "Cancelled"}
UNIT_KIND = {"FOOD_TRUCK": "Food truck", "ROUTE_TRUCK": "Food truck on a route", "GAS_CART": "Mobile cart with gas", "NIGHT_MARKET": "Night market"}
ACTION_TEXT = {"WARNING": "Written warning", "FINE": "Fine", "SEIZURE": "Goods seized"}
PAY_WORDS = {"UPI": "by UPI", "CARD": "by card", "CASH": "in cash at the counter"}


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


def _mask(mobile: Optional[str]) -> Optional[str]:
    return f"{mobile[:2]}••••••{mobile[-2:]}" if mobile and len(mobile) >= 6 else None


async def _settings(db: AsyncSession, tenant_id: str) -> Dict:
    return await get_setting(db, tenant_id, "vending")


async def _new_ref(db: AsyncSession, tenant_id: str, kind: str, width: int = 4) -> str:
    prefix = ((await _settings(db, tenant_id)).get("prefixes") or {}).get(kind) or kind.upper()[:3]
    year = today().year
    return f"{prefix}-{year}-{await next_number(db, tenant_id, f'vending-{kind}-{year}'):0{width}d}"


async def _decide(db: AsyncSession, ctx: TrlContext, *, kind: str, text: str, on: datetime.date, zone_id: Optional[str] = None) -> TrlTvcDecision:
    d = TrlTvcDecision(tenant_id=ctx.tenant_id, ref_no=await _new_ref(db, ctx.tenant_id, "decision", 3), decided_on=on, kind=kind, zone_id=zone_id,
                       text=text, recorded_by=ctx.username)
    db.add(d)
    await db.flush()
    return d


async def _counts(db: AsyncSession, tenant_id: str) -> Dict[str, Dict[str, int]]:
    """Certified and waiting vendors, by zone."""
    out: Dict[str, Dict[str, int]] = {}
    for zone_id, status, n in (await db.execute(select(TrlVendor.zone_id, TrlVendor.status, func.count()).where(TrlVendor.tenant_id == tenant_id)
                                                .group_by(TrlVendor.zone_id, TrlVendor.status))).all():
        out.setdefault(zone_id or "", {})[status] = n
    return out


# ------------------------------------------------------------------------------------------------
# The picture: how many vend, where, and what the committee is doing
# ------------------------------------------------------------------------------------------------

@router.get("/vending/summary")
async def vending_summary(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Street vending in figures: certified vendors and spots, the Act's cap, the survey, the committee, and what needs doing."""
    ctx.require("vending.view")
    s = await _settings(db, ctx.tenant_id)
    now = today()
    V = TrlVendor
    by_status = dict((await db.execute(select(V.status, func.count()).where(V.tenant_id == ctx.tenant_id).group_by(V.status))).all())
    certified = select(V).where(V.tenant_id == ctx.tenant_id, V.status == "CERTIFIED")
    rows = (await db.execute(certified)).scalars().all()
    zones = (await db.execute(select(TrlVendZone).where(TrlVendZone.tenant_id == ctx.tenant_id, TrlVendZone.is_active.is_(True)))).scalars().all()
    survey_year = await db.scalar(select(func.max(V.survey_year)).where(V.tenant_id == ctx.tenant_id))
    members = (await db.execute(select(TrlTvcMember).where(TrlTvcMember.tenant_id == ctx.tenant_id, or_(TrlTvcMember.term_to.is_(None), TrlTvcMember.term_to >= now)))).scalars().all()
    from .vend_more import next_and_last
    committee = await next_and_last(db, ctx.tenant_id, await get_setting(db, ctx.tenant_id, "vending.committee") or {})
    last_audit = datetime.date.fromisoformat(committee["lastAudit"]) if committee.get("lastAudit") else None
    units = (await db.execute(select(TrlMobileUnit).where(TrlMobileUnit.tenant_id == ctx.tenant_id))).scalars().all()
    every = int(s.get("gasCheckDays") or 42)
    actions = (await db.execute(select(TrlVendAction.kind, TrlVendAction.status, TrlVendAction.on_date).where(TrlVendAction.tenant_id == ctx.tenant_id))).all()
    reloc = (await db.execute(select(TrlRelocation).where(TrlRelocation.tenant_id == ctx.tenant_id, TrlRelocation.move_by >= now - datetime.timedelta(days=30)))).scalars().all()
    disputes = dict((await db.execute(select(TrlVendDispute.status, func.count()).where(TrlVendDispute.tenant_id == ctx.tenant_id)
                                      .group_by(TrlVendDispute.status))).all())
    return {
        "certified": len(rows), "waiting": by_status.get("WAITING", 0), "notEligible": by_status.get("NOT_ELIGIBLE", 0),
        "counted": sum(by_status.values()), "spots": sum(z.spots for z in zones if z.kind != "NONE"), "zones": len(zones),
        "population": int(s.get("population") or 0), "populationNote": s.get("populationNote"), "capPercent": s.get("capPercent"),
        "cap": vending_cap(int(s.get("population") or 0), float(s.get("capPercent") or 2.5)),
        "surveyYear": survey_year, "nextSurvey": survey_year + int(s.get("surveyEveryYears") or 5) if survey_year else None,
        "byKind": [{"kind": k, "text": t, "count": sum(1 for v in rows if v.kind == k)} for k, t in VENDOR_KIND.items()],
        "groups": [{"label": "Women", "count": sum(1 for v in rows if v.is_woman)},
                   {"label": "SC and ST vendors", "count": sum(1 for v in rows if v.social in ("SC", "ST"))},
                   {"label": "Vendors with a disability", "count": sum(1 for v in rows if v.has_disability)}],
        "committee": {"members": len(members), "chair": next((m.name for m in members if m.role == "CHAIR"), None),
                      "vendorMembers": sum(1 for m in members if m.role == "VENDOR"),
                      "vendorWomen": sum(1 for m in members if m.role == "VENDOR" and m.is_woman),
                      "nextMeeting": committee.get("nextMeeting"), "lastAudit": committee.get("lastAudit"),
                      "nextAudit": add_months(last_audit, int(committee.get("auditEveryMonths") or 12)) if last_audit else None},
        "gasDue": sum(1 for u in units if not u.gas_checked_on or u.gas_checked_on + datetime.timedelta(days=every) <= now + datetime.timedelta(days=7)),
        "finesDue": sum(1 for k, st, _ in actions if k == "FINE" and st == "DUE"),
        "goodsHeld": sum(1 for k, st, _ in actions if k == "SEIZURE" and st == "HELD"),
        "actions30": sum(1 for _, _, d in actions if d >= now - datetime.timedelta(days=30)),
        "relocations": len(reloc), "disputes": {"committee": disputes.get("WITH_COMMITTEE", 0), "court": disputes.get("IN_COURT", 0)},
        "kept": s.get("kept") or [], "today": now,
    }


# ------------------------------------------------------------------------------------------------
# Zones and the lottery (TRL-T23, T24)
# ------------------------------------------------------------------------------------------------

async def _zone(db: AsyncSession, tenant_id: str, code: str, *, lock: bool = False) -> TrlVendZone:
    stmt = select(TrlVendZone).where(TrlVendZone.tenant_id == tenant_id, func.upper(TrlVendZone.code) == code.strip().upper())
    if lock:
        stmt = stmt.with_for_update()
    z = await db.scalar(stmt)
    if z is None:
        raise not_found(f"No zone {code}.")
    return z


def _zone_row(z: TrlVendZone, counts: Dict, ward: Optional[Ward]) -> Dict:
    c = counts.get(z.id, {})
    held, waiting = c.get("CERTIFIED", 0), c.get("WAITING", 0)
    return {"id": z.id, "code": z.code, "name": z.name, "kind": z.kind, "kindText": KIND_TEXT[z.kind], "spots": z.spots, "held": held,
            "free": max(z.spots - held, 0), "waiting": waiting, "hours": z.hours,
            "ward": {"id": ward.id, "number": ward.ward_number, "name": ward.ward_name} if ward else None}


@router.get("/vending/zones")
async def list_zones(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The zones, with their spots taken and the vendors waiting."""
    ctx.require("vending.view")
    stmt = select(TrlVendZone).where(TrlVendZone.tenant_id == ctx.tenant_id, TrlVendZone.is_active.is_(True))
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlVendZone.name.ilike(q), TrlVendZone.code.ilike(q)))
    rows, total = await paginate(db, stmt.order_by(TrlVendZone.code), skip, limit)
    counts = await _counts(db, ctx.tenant_id)
    return page([_zone_row(z, counts, await db.get(Ward, z.ward_id)) for (z,) in rows], total, skip, limit)


async def _lottery_view(db: AsyncSession, lot: TrlVendLottery) -> Dict:
    result = loads(lot.result_json, [])
    names = {v.id: v for v in (await db.execute(select(TrlVendor).where(TrlVendor.id.in_([r["vendorId"] for r in result] or [""])))).scalars().all()}
    return {"drawnOn": lot.drawn_on, "spots": lot.spots, "entrants": lot.entrants, "seed": lot.seed, "drawnBy": await person_name(db, lot.drawn_by),
            "winners": [{"surveyNo": r["surveyNo"], "name": names[r["vendorId"]].name if r["vendorId"] in names else "", "spot": r["spot"],
                         "kept": r.get("kept"), "covNo": names[r["vendorId"]].cov_no if r["vendorId"] in names else None} for r in result]}


@router.get("/vending/zones/{code}")
async def get_zone(code: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """One zone: its spots, the committee's decisions about it, the next draw's kept spots, and the last draw."""
    ctx.require("vending.view")
    z = await _zone(db, ctx.tenant_id, code)
    s = await _settings(db, ctx.tenant_id)
    out = _zone_row(z, await _counts(db, ctx.tenant_id), await db.get(Ward, z.ward_id))
    decisions = (await db.execute(select(TrlTvcDecision).where(TrlTvcDecision.zone_id == z.id).order_by(TrlTvcDecision.decided_on.desc()).limit(10))).scalars().all()
    last = await db.scalar(select(TrlVendLottery).where(TrlVendLottery.zone_id == z.id).order_by(TrlVendLottery.created_at.desc()).limit(1))
    out.update({"decisions": [{"refNo": d.ref_no, "on": d.decided_on, "text": d.text} for d in decisions],
                "keptPlan": kept_spots(min(out["free"], out["waiting"]), s.get("kept") or []),
                "drawNeeded": z.kind == "RESTRICTED" and out["free"] > 0 and out["waiting"] > out["free"],
                "lastDraw": await _lottery_view(db, last) if last else None})
    return out


@router.post("/vending/zones/{code}/change")
async def change_zone(code: str, payload: ZoneChangeIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Changes a zone's kind, spots or hours, as the Town Vending Committee decided. The decision is kept with the zone."""
    ctx.require("vending.manage")
    z = await _zone(db, ctx.tenant_id, code, lock=True)
    if payload.decided_on > today():
        raise bad_request("The committee's decision cannot be dated in the future.")
    held = (await _counts(db, ctx.tenant_id)).get(z.id, {}).get("CERTIFIED", 0)
    spots = 0 if payload.kind == "NONE" else payload.spots
    if payload.kind != "NONE" and spots < held:
        raise bad_request(f"{held} certified vendors hold spots here. Move some first, or keep at least {held} spots.")
    if payload.kind != "NONE" and spots == 0:
        raise bad_request("A zone where vending is allowed needs at least one spot.")
    old = {"kind": z.kind, "spots": z.spots, "hours": z.hours}
    z.kind, z.spots, z.hours = payload.kind, spots, payload.hours
    d = await _decide(db, ctx, kind="ZONE", text=payload.decision, on=payload.decided_on, zone_id=z.id)
    audit(db, ctx, "ZONE", "vend_zone", z.id, old, {"kind": z.kind, "spots": z.spots, "hours": z.hours, "decision": d.ref_no})
    await db.commit()
    note = f" {held} certified vendors are still here: move them with the notice the Act requires." if payload.kind == "NONE" and held else ""
    return {"zone": await get_zone(z.code, ctx, db), "message": f"{z.name} is now {KIND_TEXT[z.kind].lower()}, decision {d.ref_no}.{note}"}


async def _certify(db: AsyncSession, v: TrlVendor, z: TrlVendZone, s: Dict, now: datetime.date) -> None:
    """Gives a vendor the next free spot in the zone, a certificate of vending and its ID card."""
    taken = set((await db.execute(select(TrlVendor.spot_no).where(TrlVendor.zone_id == z.id, TrlVendor.status == "CERTIFIED"))).scalars().all())
    spot = next(str(i) for i in range(1, z.spots + 1) if str(i) not in taken)
    v.status, v.zone_id, v.spot_no, v.waiting_rank = "CERTIFIED", z.id, spot, None
    v.cov_no = v.cov_no or await _new_ref(db, v.tenant_id, "certificate")
    v.issued_on, v.valid_to = now, add_months(now, 12 * int(s.get("certificateYears") or 3)) - datetime.timedelta(days=1)


async def _tell_user_charges(db: AsyncSession, ctx: TrlContext, *vendor_ids: str) -> None:
    """A certified vendor's fee account opens, or moves zone, with the certificate (SRS UCH-FR-016)."""
    from app.api.v1.uch.users import registers_changed
    await db.flush()
    await registers_changed(db, ctx.tenant_id, ctx.username, vendors=vendor_ids)


async def _rerank(db: AsyncSession, zone_id: str) -> None:
    waiting = (await db.execute(select(TrlVendor).where(TrlVendor.zone_id == zone_id, TrlVendor.status == "WAITING")
                                .order_by(TrlVendor.waiting_rank, TrlVendor.survey_no))).scalars().all()
    for i, v in enumerate(waiting, start=1):
        v.waiting_rank = i


@router.post("/vending/zones/{code}/draw")
async def draw(code: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Draws a restricted zone's free spots among the vendors waiting for it, with spots kept for each group as the committee set.
    The winners get their certificates of vending; the others stay on the waiting list in their order.
    """
    ctx.require("vending.manage")
    z = await _zone(db, ctx.tenant_id, code, lock=True)
    s = await _settings(db, ctx.tenant_id)
    now = today()
    row = _zone_row(z, await _counts(db, ctx.tenant_id), None)
    if z.kind != "RESTRICTED":
        raise conflict("Only a restricted zone's spots go by lottery.")
    if row["free"] == 0:
        raise conflict("Every spot in this zone is taken.")
    from app.api.v1.uch.vendors import renewal_block
    waiting = (await db.execute(select(TrlVendor).where(TrlVendor.zone_id == z.id, TrlVendor.status == "WAITING").with_for_update())).scalars().all()
    waiting = [v for v in waiting if not await renewal_block(db, ctx.tenant_id, v.id)]  # vending fees of an earlier certificate come first (UCH-FR-016)
    if len(waiting) <= row["free"]:
        raise conflict("Every vendor waiting fits: give them spots without a draw.")
    seed = secrets.randbelow(900000) + 100000
    entrants = [{"id": v.id, "surveyNo": v.survey_no, "isWoman": v.is_woman, "social": v.social, "hasDisability": v.has_disability} for v in waiting]
    winners = draw_spots(entrants, row["free"], s.get("kept") or [], seed)
    by_id = {v.id: v for v in waiting}
    result = []
    for w in winners:
        v = by_id[w["id"]]
        await _certify(db, v, z, s, now)
        await db.flush()
        result.append({"vendorId": v.id, "surveyNo": v.survey_no, "spot": v.spot_no, "kept": w["kept"]})
    await _rerank(db, z.id)
    kept_n = sum(1 for r in result if r["kept"])
    d = await _decide(db, ctx, kind="LOTTERY", on=now, zone_id=z.id,
                      text=f"Lottery for the {row['free']} free {z.name} spots among {len(waiting)} vendors, {kept_n} of them kept spots; seed {seed}.")
    lot = TrlVendLottery(tenant_id=ctx.tenant_id, zone_id=z.id, drawn_on=now, spots=row["free"], entrants=len(waiting), seed=seed,
                         result_json=dumps(result), decision_id=d.id, drawn_by=ctx.username)
    db.add(lot)
    audit(db, ctx, "DRAW", "vend_zone", z.id, None, {"seed": seed, "spots": row["free"], "entrants": len(waiting)})
    await _tell_user_charges(db, ctx, *[r["vendorId"] for r in result])
    await db.commit()
    return {"draw": await _lottery_view(db, lot),
            "message": f"{len(result)} vendors won spots and hold certificates of vending; {len(waiting) - len(result)} stay on the waiting list in order."}


# ------------------------------------------------------------------------------------------------
# Vendors and certificates (TRL-T22, T24)
# ------------------------------------------------------------------------------------------------

async def _vendor(db: AsyncSession, tenant_id: str, key: str, *, lock: bool = False) -> TrlVendor:
    k = key.strip().upper()
    stmt = select(TrlVendor).where(TrlVendor.tenant_id == tenant_id, or_(func.upper(TrlVendor.survey_no) == k, func.upper(TrlVendor.cov_no) == k))
    if lock:
        stmt = stmt.with_for_update()
    v = await db.scalar(stmt)
    if v is None:
        raise not_found(f"No vendor with number {key}.")
    return v


async def _vendor_row(db: AsyncSession, v: TrlVendor, zones: Dict) -> Dict:
    z = zones.get(v.zone_id)
    if v.zone_id and z is None:
        z = zones[v.zone_id] = await db.get(TrlVendZone, v.zone_id)
    return {"id": v.id, "surveyNo": v.survey_no, "covNo": v.cov_no, "name": v.name, "goods": v.goods, "kind": v.kind, "kindText": VENDOR_KIND.get(v.kind, v.kind),
            "status": v.status, "statusText": STATUS_TEXT.get(v.status, v.status), "zone": {"code": z.code, "name": z.name} if z else None,
            "spotNo": v.spot_no, "waitingRank": v.waiting_rank, "validTo": v.valid_to}


@router.get("/vending/vendors")
async def list_vendors(status: Optional[str] = Query(None), zone: Optional[str] = Query(None), search: Optional[str] = Query(None),
                       skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: TrlContext = Depends(trl_context),
                       db: AsyncSession = Depends(get_read_db)):
    """The vendors counted: certified, waiting (in order) or not eligible; by zone; search a name, goods or number."""
    ctx.require("vending.view")
    V = TrlVendor
    stmt = select(V).where(V.tenant_id == ctx.tenant_id)
    if status in STATUS_TEXT:
        stmt = stmt.where(V.status == status)
    if zone:
        z = await _zone(db, ctx.tenant_id, zone)
        stmt = stmt.where(V.zone_id == z.id)
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(V.name.ilike(q), V.goods.ilike(q), V.survey_no.ilike(q), V.cov_no.ilike(q)))
    order = (V.zone_id, V.waiting_rank) if status == "WAITING" else (V.name,)
    rows, total = await paginate(db, stmt.order_by(*order), skip, limit)
    zones: Dict = {}
    return page([await _vendor_row(db, v, zones) for (v,) in rows], total, skip, limit)


async def vendor_detail(db: AsyncSession, v: TrlVendor) -> Dict:
    from .licensing import city_name
    out = await _vendor_row(db, v, {})
    acts = (await db.execute(select(TrlVendAction).where(TrlVendAction.vendor_id == v.id).order_by(TrlVendAction.on_date.desc()))).scalars().all()
    disputes = (await db.execute(select(TrlVendDispute).where(TrlVendDispute.vendor_id == v.id))).scalars().all()
    cert = await get_setting(db, v.tenant_id, "certificate") or {}
    out.update({"mobile": _mask(v.mobile), "isWoman": v.is_woman, "social": v.social, "hasDisability": v.has_disability, "surveyYear": v.survey_year,
                "issuedOn": v.issued_on, "notEligibleReason": v.not_eligible_reason, "city": await city_name(db, v.tenant_id),
                "signerTitle": cert.get("signerTitle"),
                "actions": [{"refNo": a.ref_no, "on": a.on_date, "kind": a.kind, "kindText": ACTION_TEXT[a.kind], "reason": a.reason,
                             "amount": float(a.amount) if a.amount is not None else None, "status": a.status} for a in acts],
                "disputes": [{"about": d.about, "filedOn": d.filed_on, "status": d.status, "caseRef": d.case_ref} for d in disputes]})
    from .vend_more import vendor_more
    out.update(await vendor_more(db, v))
    if v.zone_id:
        z = await db.get(TrlVendZone, v.zone_id)
        out["zone"].update({"kind": z.kind, "hours": z.hours})
    return out


@router.get("/vending/vendors/{key}")
async def get_vendor(key: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """One vendor, by survey or certificate number: the ID card, and every warning, fine, seizure and appeal."""
    ctx.require("vending.view")
    return await vendor_detail(db, await _vendor(db, ctx.tenant_id, key))


@router.post("/vending/vendors/{key}/certify")
async def certify(key: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Gives a waiting vendor a spot in a zone free to vend that has one: no draw is needed there."""
    ctx.require("vending.manage")
    v = await _vendor(db, ctx.tenant_id, key, lock=True)
    if v.status != "WAITING" or not v.zone_id:
        raise conflict("Only a vendor waiting for a spot in a zone can be given one.")
    from app.api.v1.uch.vendors import renewal_block
    owing = await renewal_block(db, ctx.tenant_id, v.id)
    if owing:
        raise conflict(owing)
    z = await db.scalar(select(TrlVendZone).where(TrlVendZone.id == v.zone_id).with_for_update())
    row = _zone_row(z, await _counts(db, ctx.tenant_id), None)
    if z.kind == "NONE":
        raise conflict("Vending is not allowed in this zone. Offer the vendor another zone.")
    if row["free"] == 0:
        raise conflict(f"Every spot in {z.name} is taken.")
    if z.kind == "RESTRICTED" and row["waiting"] > row["free"]:
        raise conflict(f"{row['waiting']} vendors wait for {row['free']} spots in {z.name}: the spots go by lottery.")
    await _certify(db, v, z, await _settings(db, ctx.tenant_id), today())
    await _tell_user_charges(db, ctx, v.id)
    await _rerank(db, z.id)
    audit(db, ctx, "CERTIFY", "vendor", v.id, None, {"covNo": v.cov_no, "zone": z.code, "spot": v.spot_no})
    await db.commit()
    return {"vendor": await vendor_detail(db, v), "message": f"Certificate of vending {v.cov_no} issued: {z.name}, spot {v.spot_no}, to {_day(v.valid_to)}."}


# ------------------------------------------------------------------------------------------------
# The committee (TRL-T22)
# ------------------------------------------------------------------------------------------------

@router.get("/vending/decisions")
async def list_decisions(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100),
                         ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """What the Town Vending Committee decided, newest first."""
    ctx.require("vending.view")
    stmt = select(TrlTvcDecision).where(TrlTvcDecision.tenant_id == ctx.tenant_id)
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlTvcDecision.text.ilike(q), TrlTvcDecision.ref_no.ilike(q)))
    rows, total = await paginate(db, stmt.order_by(TrlTvcDecision.decided_on.desc(), TrlTvcDecision.ref_no.desc()), skip, limit)
    from .vend_more import reasons_of
    why = await reasons_of(db, [d.id for (d,) in rows])
    return page([{"refNo": d.ref_no, "on": d.decided_on, "kind": d.kind, "text": d.text, **why.get(d.id, {"reason": None, "meetingNo": None})} for (d,) in rows], total, skip, limit)


@router.get("/vending/members")
async def list_members(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The committee's members: the chair, officials, vendors' elected members and others."""
    ctx.require("vending.view")
    stmt = select(TrlTvcMember).where(TrlTvcMember.tenant_id == ctx.tenant_id, or_(TrlTvcMember.term_to.is_(None), TrlTvcMember.term_to >= today()))
    if search and search.strip():
        stmt = stmt.where(TrlTvcMember.name.ilike(f"%{search.strip()}%"))
    order = {"CHAIR": 0, "OFFICIAL": 1, "VENDOR": 2, "CIVIL": 3}
    rows, total = await paginate(db, stmt.order_by(TrlTvcMember.role, TrlTvcMember.name), skip, limit)
    items = sorted([{"id": m.id, "name": m.name, "role": m.role, "isWoman": m.is_woman, "termTo": m.term_to} for (m,) in rows], key=lambda m: order.get(m["role"], 9))
    return page(items, total, skip, limit)


# ------------------------------------------------------------------------------------------------
# Food trucks and night markets (TRL-T25)
# ------------------------------------------------------------------------------------------------

def _unit_row(u: TrlMobileUnit, every: int, now: datetime.date) -> Dict:
    due = u.gas_checked_on + datetime.timedelta(days=every) if u.gas_checked_on else now
    state = "FAILED" if u.gas_ok is False else "OVERDUE" if due < now else "DUE" if due <= now + datetime.timedelta(days=7) else "OK"
    return {"licenceNo": u.licence_no, "name": u.name, "kind": u.kind, "kindText": UNIT_KIND.get(u.kind, u.kind), "operator": u.operator, "place": u.place,
            "hours": u.hours, "stalls": u.stalls, "validTo": u.valid_to, "gasCheckedOn": u.gas_checked_on, "gasDue": due, "gasState": state,
            "gasNote": u.gas_note}


@router.get("/vending/units")
async def list_units(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                     ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Food trucks, gas carts and night markets, with the state of each gas and fire check."""
    ctx.require("vending.view")
    stmt = select(TrlMobileUnit).where(TrlMobileUnit.tenant_id == ctx.tenant_id)
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlMobileUnit.name.ilike(q), TrlMobileUnit.licence_no.ilike(q), TrlMobileUnit.place.ilike(q), TrlMobileUnit.operator.ilike(q)))
    rows, total = await paginate(db, stmt.order_by(TrlMobileUnit.licence_no), skip, limit)
    every = int((await _settings(db, ctx.tenant_id)).get("gasCheckDays") or 42)
    return page([_unit_row(u, every, today()) for (u,) in rows], total, skip, limit)


@router.post("/vending/units/{licence_no}/gas-check")
async def gas_check(licence_no: str, payload: GasCheckIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Records the gas and fire check: cylinders, regulator, hose and extinguisher. A failed check needs a note."""
    ctx.require("vending.enforce")
    u = await db.scalar(select(TrlMobileUnit).where(TrlMobileUnit.tenant_id == ctx.tenant_id, func.upper(TrlMobileUnit.licence_no) == licence_no.strip().upper())
                        .with_for_update())
    if u is None:
        raise not_found(f"No food truck or market {licence_no}.")
    if not payload.ok and not (payload.note or "").strip():
        raise bad_request("Say what failed, so the operator can put it right.")
    u.gas_checked_on, u.gas_ok, u.gas_note = today(), payload.ok, (payload.note or "").strip() or None
    audit(db, ctx, "GAS_CHECK", "mobile_unit", u.id, None, {"ok": payload.ok})
    await db.commit()
    every = int((await _settings(db, ctx.tenant_id)).get("gasCheckDays") or 42)
    row = _unit_row(u, every, today())
    return {"unit": row, "message": (f"Check passed. The next is due {_day(row['gasDue'])}." if payload.ok
                                     else "Check failed: the unit may not cook with gas until it passes a new check.")}


# ------------------------------------------------------------------------------------------------
# Enforcement (TRL-T26): warnings, fines, seized goods, moves and disputes
# ------------------------------------------------------------------------------------------------

async def _action_row(db: AsyncSession, a: TrlVendAction) -> Dict:
    v = await db.get(TrlVendor, a.vendor_id) if a.vendor_id else None
    at = await db.scalar(select(TrlPlace).where(TrlPlace.tenant_id == a.tenant_id, TrlPlace.ref_kind == "VEND_ACTION",
                                             TrlPlace.ref_id == a.id)) if a.id else None
    return {"lat": at.latitude if at else None, "lng": at.longitude if at else None, "refNo": a.ref_no, "on": a.on_date, "kind": a.kind, "kindText": ACTION_TEXT[a.kind], "vendorName": a.vendor_name,
            "vendorNo": (v.cov_no or v.survey_no) if v else None, "vendorStatus": STATUS_TEXT.get(v.status) if v else "Not counted in the survey",
            "place": a.place, "reason": a.reason, "amount": float(a.amount) if a.amount is not None else None, "items": loads(a.items_json, []),
            "perishable": a.perishable, "returnBy": a.return_by, "status": a.status, "closedOn": a.closed_on, "receiptNo": a.receipt_no, "note": a.note}


@router.get("/vending/actions")
async def list_actions(show: str = Query("recent"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                       limit: int = Query(20, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Warnings, fines and seizures: `show` recent (the last 30 days), fines (not paid), goods (still held), or all."""
    ctx.require("vending.view")
    A = TrlVendAction
    stmt = select(A).where(A.tenant_id == ctx.tenant_id)
    if show == "fines":
        stmt = stmt.where(A.kind == "FINE", A.status == "DUE")
    elif show == "goods":
        stmt = stmt.where(A.kind == "SEIZURE", A.status == "HELD")
    elif show != "all":
        stmt = stmt.where(A.on_date >= today() - datetime.timedelta(days=30))
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(A.vendor_name.ilike(q), A.ref_no.ilike(q), A.place.ilike(q), A.reason.ilike(q)))
    rows, total = await paginate(db, stmt.order_by(A.on_date.desc(), A.ref_no.desc()), skip, limit)
    return page([await _action_row(db, a) for (a,) in rows], total, skip, limit)


@router.get("/vending/fines")
async def fine_list(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The fines the scheme sets, for the form."""
    ctx.require("vending.view")
    s = await _settings(db, ctx.tenant_id)
    return {"fines": s.get("fines") or [], "returnWorkingDays": int(s.get("returnWorkingDays") or 2), "appealDays": int(s.get("appealDays") or 30)}


@router.post("/vending/actions", status_code=201)
async def record_action(payload: VendActionIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """
    Records a warning, a fine or a seizure in the street. A fine is one the scheme sets. Seized goods are listed, and the list
    is the vendor's receipt for them; goods that spoil go back the same day, other goods within the working days set.
    """
    ctx.require("vending.enforce")
    s = await _settings(db, ctx.tenant_id)
    now = today()
    v = await _vendor(db, ctx.tenant_id, payload.vendor) if (payload.vendor or "").strip() else None
    name = v.name if v else (payload.vendor_name or "").strip()
    if not name:
        raise bad_request("Give the vendor's certificate or survey number, or their name if they were not counted.")
    zone = await db.scalar(select(TrlVendZone).where(TrlVendZone.tenant_id == ctx.tenant_id, TrlVendZone.id == payload.zone_id)) if payload.zone_id else None
    amount, reason, status, return_by = None, (payload.reason or "").strip(), "DONE", None
    if payload.kind == "FINE":
        fine = next((f for f in s.get("fines") or [] if f["code"] == payload.fine_code), None)
        if fine is None:
            raise bad_request("Choose the reason for the fine from the list.")
        amount, reason, status = Decimal(str(fine["amount"])), fine["reason"], "DUE"
    elif not reason:
        raise bad_request("Say why.")
    items = [i.strip() for i in payload.items if i.strip()]
    if payload.kind == "SEIZURE":
        if not items:
            raise bad_request("List the goods seized: the list is the vendor's receipt for them.")
        status = "HELD"
        return_by = now if payload.perishable else add_working_days(now, int(s.get("returnWorkingDays") or 2))
    a = TrlVendAction(tenant_id=ctx.tenant_id, ref_no=await _new_ref(db, ctx.tenant_id, "action"), vendor_id=v.id if v else None, vendor_name=name,
                      zone_id=zone.id if zone else None, place=payload.place.strip(), on_date=now, kind=payload.kind, reason=reason, amount=amount,
                      items_json=dumps(items), perishable=payload.perishable if payload.kind == "SEIZURE" else False, return_by=return_by,
                      status=status, note=(payload.note or "").strip() or None, created_by=ctx.username)
    db.add(a)
    audit(db, ctx, payload.kind, "vend_action", a.ref_no, None, {"vendor": name, "amount": float(amount) if amount else None})
    where = ""
    if payload.latitude is not None and payload.longitude is not None:
        # where it happened: the zone is read from the point when none was chosen, and a vendor away from theirs is said so
        if not await places._inside_city(db, ctx.tenant_id, payload.longitude, payload.latitude):
            raise bad_request("Your position is outside the city. Record without it, or try again at the place.")
        found = await vend_geo.here(db, ctx.tenant_id, payload.longitude, payload.latitude, v)
        at, who = found["zone"], found["vendor"]
        if at and at["inside"] and a.zone_id is None:
            a.zone_id = at["id"]
        await db.flush()
        await places.save_place(db, ctx, "VEND_ACTION", a.id, a.ref_no, payload.latitude, payload.longitude, "INSPECTOR_GPS", payload.accuracy_m)
        if who and who["inOwnZone"] is False:
            where = f" Recorded {who['fromZoneM']} m outside their zone, {who['zone']['name']}."
        elif at and at["inside"]:
            where = f" Recorded in {at['name']}."
    await db.commit()
    appeal = int(s.get("appealDays") or 30)
    if payload.kind == "FINE":
        message = f"Fine {a.ref_no} of ₹{int(amount):,} recorded. {name} pays at the licensing counter, and can appeal within {appeal} days."
    elif payload.kind == "SEIZURE":
        message = f"Goods list {a.ref_no} given to {name}. The goods go back {'today' if payload.perishable else 'by ' + _day(return_by)}."
    else:
        message = f"Warning {a.ref_no} recorded for {name}."
    return {"action": await _action_row(db, a), "message": message + where}


async def _action(db: AsyncSession, tenant_id: str, ref: str) -> TrlVendAction:
    a = await db.scalar(select(TrlVendAction).where(TrlVendAction.tenant_id == tenant_id, func.upper(TrlVendAction.ref_no) == ref.strip().upper()).with_for_update())
    if a is None:
        raise not_found(f"No record {ref}.")
    return a


@router.post("/vending/actions/{ref}/pay")
async def pay_fine(ref: str, payload: FinePayIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Takes a fine at the licensing counter: a receipt, the fine billed and paid in the ledger for Finance, and the counter's cash."""
    ctx.require("counter.collect")
    a = await _action(db, ctx.tenant_id, ref)
    earlier = await db.scalar(select(TrlReceipt).where(TrlReceipt.tenant_id == ctx.tenant_id, TrlReceipt.idempotency_key == payload.idempotency_key))
    if earlier is not None:
        return {"action": await _action_row(db, a), "receiptNo": earlier.receipt_no, "message": f"Already paid, receipt {earlier.receipt_no}."}
    if a.kind != "FINE" or a.status != "DUE":
        raise conflict("This fine is already paid." if a.kind == "FINE" else "This is not a fine.")
    now = today()
    amount = Decimal(str(a.amount))
    receipt_no = await new_receipt_no(db, ctx.tenant_id, licence_year_of(now))
    zone = await db.get(TrlVendZone, a.zone_id) if a.zone_id else None
    receipt = TrlReceipt(tenant_id=ctx.tenant_id, receipt_no=receipt_no, ward_id=zone.ward_id if zone else None, amount=amount, payment_mode=payload.mode,
                         channel="COUNTER", idempotency_key=payload.idempotency_key, payer_name=a.vendor_name,
                         allocation_json=dumps({"VENDING_FINE": float(amount)}), verification_code=document_code("TRL_RECEIPT", receipt_no, amount),
                         collected_by=ctx.username, receipt_date=now)
    db.add(receipt)
    await db.flush()
    head = await account_head(db, ctx.tenant_id, "VENDING_FINE")
    common = dict(tenant_id=ctx.tenant_id, ward_id=receipt.ward_id, entry_date=now, component="VENDING_FINE", bucket="PENALTY", account_head=head,
                  created_by=ctx.username)
    db.add(TrlLedger(**common, txn_type="PENALTY", amount=amount, reference_no=a.ref_no, narration=f"Street vending fine, {a.reason}, {a.vendor_name}"))
    db.add(TrlLedger(**common, txn_type="PAYMENT", amount=-amount, payment_mode=payload.mode, receipt_id=receipt.id, reference_no=receipt_no,
                     narration=f"Fine paid {PAY_WORDS[payload.mode]}, {a.ref_no}"))
    a.status, a.closed_on, a.receipt_no = "PAID", now, receipt_no
    audit(db, ctx, "FINE_PAID", "vend_action", a.ref_no, None, {"receiptNo": receipt_no, "amount": float(amount)})
    await db.commit()
    return {"action": await _action_row(db, a), "receiptNo": receipt_no,
            "message": f"₹{int(amount):,} taken {PAY_WORDS[payload.mode]}, receipt {receipt_no}." + (" It goes into your day-end close." if payload.mode == "CASH" else "")}


@router.post("/vending/actions/{ref}/return")
async def return_goods(ref: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Gives seized goods back to the vendor against the goods list."""
    ctx.require("vending.enforce")
    a = await _action(db, ctx.tenant_id, ref)
    if a.kind != "SEIZURE" or a.status != "HELD":
        raise conflict("These goods are already back with the vendor." if a.kind == "SEIZURE" else "Nothing was seized here.")
    a.status, a.closed_on = "RETURNED", today()
    audit(db, ctx, "RETURN", "vend_action", a.ref_no, None, {"late": bool(a.return_by and today() > a.return_by)})
    await db.commit()
    late = a.return_by and a.closed_on > a.return_by
    return {"action": await _action_row(db, a), "message": f"Goods returned to {a.vendor_name}" + (f", {(a.closed_on - a.return_by).days} days late." if late else ".")}


@router.get("/vending/relocations")
async def list_relocations(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100),
                           ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Moves of vendors between zones, the latest first, with who has moved."""
    ctx.require("vending.view")
    stmt = select(TrlRelocation).where(TrlRelocation.tenant_id == ctx.tenant_id)
    rows, total = await paginate(db, stmt.order_by(TrlRelocation.notice_on.desc()), skip, limit)
    items = []
    for (r,) in rows:
        frm, to = await db.get(TrlVendZone, r.from_zone_id), await db.get(TrlVendZone, r.to_zone_id)
        d = await db.get(TrlTvcDecision, r.decision_id) if r.decision_id else None
        people = loads(r.vendors_json, [])
        vendors = {v.id: v for v in (await db.execute(select(TrlVendor).where(TrlVendor.id.in_([p["vendorId"] for p in people] or [""])))).scalars().all()}
        if search and search.strip() and search.strip().lower() not in f"{frm.name} {to.name}".lower():
            continue
        items.append({"id": r.id, "from": frm.name, "to": to.name, "noticeOn": r.notice_on, "moveBy": r.move_by, "decision": d.ref_no if d else None,
                      "vendors": [{"vendorId": p["vendorId"], "name": vendors[p["vendorId"]].name if p["vendorId"] in vendors else "",
                                   "covNo": vendors[p["vendorId"]].cov_no if p["vendorId"] in vendors else None, "movedOn": p.get("movedOn")} for p in people]})
    return page(items, total, skip, limit)


@router.post("/vending/relocations/{relocation_id}/moved")
async def mark_moved(relocation_id: str, payload: MovedIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """A vendor has moved: their certificate now names the new zone and a spot kept there."""
    ctx.require("vending.manage")
    r = await db.scalar(select(TrlRelocation).where(TrlRelocation.tenant_id == ctx.tenant_id, TrlRelocation.id == relocation_id).with_for_update())
    if r is None:
        raise not_found("No such move.")
    people = loads(r.vendors_json, [])
    p = next((x for x in people if x["vendorId"] == payload.vendor_id), None)
    if p is None:
        raise bad_request("This vendor is not part of this move.")
    if p.get("movedOn"):
        raise conflict("This vendor has already moved.")
    v = await db.scalar(select(TrlVendor).where(TrlVendor.id == payload.vendor_id).with_for_update())
    to = await db.scalar(select(TrlVendZone).where(TrlVendZone.id == r.to_zone_id).with_for_update())
    row = _zone_row(to, await _counts(db, ctx.tenant_id), None)
    if row["free"] == 0:
        raise conflict(f"Every spot in {to.name} is taken. The committee must add spots before the move.")
    v.status = "WAITING"  # leaves the old spot; _certify gives the new one and keeps the certificate number
    await db.flush()
    await _certify(db, v, to, await _settings(db, ctx.tenant_id), v.issued_on or today())
    await _tell_user_charges(db, ctx, v.id)
    p["movedOn"] = str(today())
    r.vendors_json = dumps(people)
    audit(db, ctx, "MOVED", "relocation", r.id, None, {"vendor": v.cov_no, "spot": v.spot_no})
    await db.commit()
    left = sum(1 for x in people if not x.get("movedOn"))
    return {"message": f"{v.name} has moved to {to.name}, spot {v.spot_no}. {left} still to move.", "left": left}


@router.get("/vending/disputes")
async def list_disputes(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100),
                        ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Appeals against fines, seizures, moves and draws, with the grievance and dispute committee or in court."""
    ctx.require("vending.view")
    stmt = select(TrlVendDispute).where(TrlVendDispute.tenant_id == ctx.tenant_id)
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(TrlVendDispute.vendor_name.ilike(q), TrlVendDispute.about.ilike(q)))
    rows, total = await paginate(db, stmt.order_by(TrlVendDispute.filed_on.desc()), skip, limit)
    text = {"WITH_COMMITTEE": "With the grievance and dispute committee", "IN_COURT": "In court", "DECIDED": "Decided"}
    return page([{"vendorName": d.vendor_name, "about": d.about, "filedOn": d.filed_on, "status": d.status, "statusText": text.get(d.status, d.status),
                  "caseRef": d.case_ref, "outcome": d.outcome} for (d,) in rows], total, skip, limit)


async def public_certificate(db: AsyncSession, tenant_id: str, number: str, city: str) -> Optional[Dict]:
    """What anyone may see of a certificate of vending by its number, for the code on the ID card: no mobile, no money."""
    v = await db.scalar(select(TrlVendor).where(TrlVendor.tenant_id == tenant_id, func.upper(TrlVendor.cov_no) == number))
    if v is None:
        return None
    z = await db.get(TrlVendZone, v.zone_id) if v.zone_id else None
    state = "IN_FORCE" if v.status == "CERTIFIED" and v.valid_to and v.valid_to >= today() else "CANCELLED" if v.status == "CANCELLED" else "ENDED"
    return {"found": True, "city": city, "licenceNo": v.cov_no, "tradeName": v.name, "trade": f"Street vendor: {v.goods}",
            "place": f"{z.name}, spot {v.spot_no}" if z and v.spot_no else (z.name if z else ""), "state": state, "validFrom": v.issued_on,
            "validTo": v.valid_to, "closedOn": None, "temporary": False, "vending": True}

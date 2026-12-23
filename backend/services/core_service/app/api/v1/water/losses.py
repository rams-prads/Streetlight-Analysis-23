"""
Water losses (SRS WTR-FR-022 and 023): what went into each DMA by its bulk meters, less what was billed or used with permission, is
lost. A DMA that loses too much gets a drive to find the leaks and illegal connections, and each one found is marked on the network
and becomes a repair job (calls.py) or a case to regularise (complaints.py).
"""
import calendar
import datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.water_calc import cycle_for_date
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.water_call_models import WaterCall, WaterCrew
from app.db.water_models import WaterBill, WaterComplaint, WaterConnection, WaterIllegalCase, utcnow
from app.db.water_network_models import (
    WaterArea, WaterAsset, WaterBalance, WaterConnectionPlace, WaterDrive, WaterFault, WaterInflow, WaterUnbilled,
)
from app.db.water_service_models import WaterRelated, WaterSewerService
from app.schemas.water_network import BalanceRun, DriveDone, DriveIn, FaultIn, InflowIn, UnbilledIn
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, get_setting, new_doc_no, not_found, notify, page, paginate, today, ward_maps, water_context,
)
from .network import area_brief, areas_of, load_area, load_asset, locate, place_connections, ward_at

router = APIRouter(route_class=WaterAPIRoute, prefix="/losses")

ZERO = Decimal("0")
LEAKS = {"LEAK": "LEAK", "MAIN_BURST": "BURST"}  # kinds of call that are a fault on the network
NEAR_PIPE_M = 60.0


def _month(text: Optional[str]) -> datetime.date:
    """The first day of the month; the last full month when none is given."""
    if text:
        try:
            return datetime.datetime.strptime(text, "%Y-%m").date()
        except ValueError:
            raise bad_request("Give the month as YYYY-MM.")
    return (today().replace(day=1) - datetime.timedelta(days=1)).replace(day=1)


def _days(first: datetime.date) -> int:
    return calendar.monthrange(first.year, first.month)[1]


def _kl(value: Any) -> Optional[str]:
    """A quantity as text, exactly as kept."""
    return None if value is None else f"{Decimal(str(value)).quantize(Decimal('0.001')).normalize():f}"


# ------------------------------------------------------------------------------------------------
# Bulk meters
# ------------------------------------------------------------------------------------------------

async def _meters(db: AsyncSession, tenant_id: str) -> List[WaterAsset]:
    return list((await db.execute(select(WaterAsset).where(WaterAsset.tenant_id == tenant_id, WaterAsset.kind == "BULK_METER", WaterAsset.status != "RETIRED")
                                  .order_by(WaterAsset.asset_no))).scalars().all())


@router.get("/inflows")
async def list_inflows(month: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Every bulk meter with the month's flow by day, so a missing day is seen."""
    ctx.require("losses.view")
    first = _month(month) if month else today().replace(day=1)
    last = first.replace(day=_days(first))
    areas, meters = await areas_of(db, ctx.tenant_id, active=False), await _meters(db, ctx.tenant_id)
    words = (search or "").strip().lower()
    if words:
        meters = [m for m in meters if words in f"{m.asset_no} {m.name} {areas[m.into_area_id].name if m.into_area_id in areas else ''}".lower()]
    shown = meters[skip:skip + limit]
    rows = (await db.execute(select(WaterInflow).where(WaterInflow.asset_id.in_([m.id for m in shown] or ["__none__"]), WaterInflow.day >= first,
                                                       WaterInflow.day <= last).order_by(WaterInflow.day))).scalars().all()
    by_meter: Dict[str, List[WaterInflow]] = {}
    for r in rows:
        by_meter.setdefault(r.asset_id, []).append(r)
    upto = min(last, today() - datetime.timedelta(days=1))
    expected = max((upto - first).days + 1, 0)
    items = []
    for m in shown:
        mine = by_meter.get(m.id, [])
        items.append({"assetNo": m.asset_no, "name": m.name, "status": m.status, "intoArea": area_brief(areas.get(m.into_area_id or "")),
                      "fromArea": area_brief(areas.get(m.from_area_id or "")), "totalKl": _kl(sum((r.kl for r in mine), ZERO)), "daysRead": len(mine),
                      "daysMissing": max(expected - sum(1 for r in mine if r.day <= upto), 0),
                      "days": [{"day": r.day, "kl": _kl(r.kl), "source": r.source, "by": r.by} for r in mine]})
    return {**page(items, len(meters), skip, limit), "month": first.strftime("%Y-%m"), "daysInMonth": _days(first)}


@router.post("/inflows")
async def record_inflows(payload: InflowIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Each day's flow through the bulk meters, typed in or sent by SCADA (E-19). A day sent again is corrected."""
    ctx.require("losses.record")
    meters = {m.asset_no: m for m in await _meters(db, ctx.tenant_id)}
    latest: Dict[Tuple[str, datetime.date], Decimal] = {}
    for r in payload.rows:
        m = meters.get(r.asset_no.strip().upper())
        if m is None:
            raise bad_request(f"{r.asset_no} is not a bulk meter on the network.")
        if r.day > today():
            raise bad_request("A day in the future cannot be recorded.")
        latest[(m.id, r.day)] = r.kl
    have = {(x.asset_id, x.day): x for x in (await db.execute(select(WaterInflow).where(
        WaterInflow.tenant_id == ctx.tenant_id, WaterInflow.asset_id.in_({a for a, _ in latest}), WaterInflow.day >= min(d for _, d in latest),
        WaterInflow.day <= max(d for _, d in latest)))).scalars().all()}
    changed = []
    for (asset_id, day), kl in latest.items():
        x = have.get((asset_id, day))
        if x is None:
            db.add(WaterInflow(tenant_id=ctx.tenant_id, asset_id=asset_id, day=day, kl=kl, source=payload.source, by=ctx.username))
        else:
            if x.kl != kl:
                changed.append({"day": day, "was": _kl(x.kl), "now": _kl(kl)})
            x.kl, x.source, x.by, x.at = kl, payload.source, ctx.username, utcnow()
    audit(db, ctx, "INFLOW_RECORDED", "inflow", None, changed or None, {"days": len(latest), "source": payload.source})
    await db.commit()
    return {"message": f"{len(latest)} readings saved", "saved": len(latest), "corrected": len(changed)}


# ------------------------------------------------------------------------------------------------
# Water used and not billed, with permission
# ------------------------------------------------------------------------------------------------

@router.get("/unbilled")
async def list_unbilled(month: Optional[str] = Query(None), area_id: Optional[str] = Query(None, alias="areaId"), search: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context),
                        db: AsyncSession = Depends(get_read_db)):
    ctx.require("losses.view")
    first = _month(month)
    stmt = select(WaterUnbilled, WaterArea).join(WaterArea, WaterArea.id == WaterUnbilled.area_id).where(
        WaterUnbilled.tenant_id == ctx.tenant_id, WaterUnbilled.month == first.strftime("%Y-%m"))
    if area_id:
        stmt = stmt.where(WaterUnbilled.area_id == area_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterUnbilled.note.ilike(like), WaterArea.name.ilike(like), WaterArea.code.ilike(like)))
    uses = {u["code"]: u for u in await get_setting(db, ctx.tenant_id, "losses.unbilledUses")}
    rows, total = await paginate(db, stmt.order_by(WaterUnbilled.at.desc()), skip, limit)
    return {**page([{"id": u.id, "area": area_brief(a), "month": u.month, "use": u.use, "useEn": uses.get(u.use, {}).get("en", u.use), "kl": _kl(u.kl), "note": u.note,
                     "by": u.by, "at": u.at} for u, a in rows], total, skip, limit), "month": first.strftime("%Y-%m"), "uses": list(uses.values())}


@router.post("/unbilled", status_code=201)
async def add_unbilled(payload: UnbilledIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("losses.record")
    a = await load_area(db, ctx, payload.area_id)
    if a.kind != "DMA":
        raise bad_request("Record it in the DMA where the water was used.")
    if payload.use not in {u["code"] for u in await get_setting(db, ctx.tenant_id, "losses.unbilledUses")}:
        raise bad_request("Choose the use from the list.")
    if _month(payload.month) > today():
        raise bad_request("That month has not started.")
    u = WaterUnbilled(tenant_id=ctx.tenant_id, area_id=a.id, month=payload.month, use=payload.use, kl=payload.kl, note=(payload.note or "").strip() or None, by=ctx.username)
    db.add(u)
    await db.flush()
    audit(db, ctx, "UNBILLED_ADDED", "unbilled", u.id, None, payload.model_dump())
    await db.commit()
    return {"message": "Recorded", "id": u.id}


@router.delete("/unbilled/{row_id}")
async def remove_unbilled(row_id: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("losses.manage")
    u = await db.scalar(select(WaterUnbilled).where(WaterUnbilled.id == row_id, WaterUnbilled.tenant_id == ctx.tenant_id))
    if u is None:
        raise not_found("That line was not found.")
    audit(db, ctx, "UNBILLED_REMOVED", "unbilled", u.id, {"month": u.month, "use": u.use, "kl": _kl(u.kl)}, None)
    await db.delete(u)
    await db.commit()
    return {"message": "Line removed"}


# ------------------------------------------------------------------------------------------------
# The monthly balance
# ------------------------------------------------------------------------------------------------

async def _inflow_by_area(db: AsyncSession, tenant_id: str, first: datetime.date) -> Dict[str, Tuple[Optional[Decimal], int]]:
    """area -> (kL in the month, days read). A meter's missing days are taken at its own average; a meter never read leaves it unknown."""
    days = _days(first)
    sums = {a: (Decimal(str(kl)), n) for a, kl, n in (await db.execute(select(WaterInflow.asset_id, func.sum(WaterInflow.kl), func.count()).where(
        WaterInflow.tenant_id == tenant_id, WaterInflow.day >= first, WaterInflow.day <= first.replace(day=days)).group_by(WaterInflow.asset_id))).all()}
    out: Dict[str, Tuple[Optional[Decimal], int]] = {}
    for m in await _meters(db, tenant_id):
        kl, read = sums.get(m.id, (None, 0))
        month = kl / read * days if read else None
        for area_id, sign in ((m.into_area_id, 1), (m.from_area_id, -1)):
            if area_id:
                before, least = out.get(area_id, (ZERO, days))
                out[area_id] = (None if before is None or month is None else before + sign * month, min(least, read))
    return out


async def compute_balances(db: AsyncSession, tenant_id: str, first: datetime.date, by: str) -> List[WaterBalance]:
    """Works out (or works out again) the month for every DMA and pressure zone. Does not commit."""
    await place_connections(db, tenant_id)
    month, days = first.strftime("%Y-%m"), _days(first)
    rule = await get_setting(db, tenant_id, "losses.rule", as_of=first)
    guess = {k: Decimal(str(v)) for k, v in (rule.get("unmeteredKlPerMonth") or {}).items()}
    months = int(await get_setting(db, tenant_id, "billing.cycleMonths"))
    cycle = cycle_for_date(first, months)
    areas, inflow = await areas_of(db, tenant_id), await _inflow_by_area(db, tenant_id, first)
    P, C, B = WaterConnectionPlace, WaterConnection, WaterBill
    connections = dict((await db.execute(select(P.dma_id, func.count()).join(C, C.id == P.connection_id).where(
        P.tenant_id == tenant_id, C.status == "ACTIVE", P.dma_id.is_not(None),
        C.id.not_in(select(WaterRelated.connection_id).where(WaterRelated.tenant_id == tenant_id, WaterRelated.kind == "UNIT")),  # counted once, with their building
        C.id.not_in(select(WaterSewerService.connection_id).where(WaterSewerService.tenant_id == tenant_id, WaterSewerService.kind == "SEWER_ONLY"))).group_by(P.dma_id))).all())
    metered: Dict[str, Decimal] = {}
    unmetered: Dict[str, Decimal] = {}
    billed: Dict[str, int] = {}
    for dma_id, basis, category, n, kl in (await db.execute(select(P.dma_id, B.basis, B.category_code, func.count(), func.coalesce(func.sum(B.consumption_kl), 0))
                                                            .join(P, P.connection_id == B.connection_id).where(B.tenant_id == tenant_id, B.cycle == cycle, B.basis.not_in(["SHARED", "SEWER"]), P.dma_id.is_not(None))
                                                            .group_by(P.dma_id, B.basis, B.category_code))).all():
        billed[dma_id] = billed.get(dma_id, 0) + n
        if basis == "FLAT":
            unmetered[dma_id] = unmetered.get(dma_id, ZERO) + n * guess.get(category, ZERO)
        else:
            metered[dma_id] = metered.get(dma_id, ZERO) + Decimal(str(kl)) / months
    unbilled = {a: Decimal(str(kl)) for a, kl in (await db.execute(select(WaterUnbilled.area_id, func.sum(WaterUnbilled.kl)).where(
        WaterUnbilled.tenant_id == tenant_id, WaterUnbilled.month == month).group_by(WaterUnbilled.area_id))).all()}
    have = {b.area_id: b for b in (await db.execute(select(WaterBalance).where(WaterBalance.tenant_id == tenant_id, WaterBalance.month == month))).scalars().all()}
    out = []
    for a in areas.values():
        inside = [a.id] if a.kind == "DMA" else [d.id for d in areas.values() if d.parent_id == a.id]
        known, read = inflow.get(a.id, (None, 0))
        if a.kind == "ZONE" and a.id not in inflow and inside:  # no meter of its own: what its DMAs took
            parts = [inflow.get(d, (None, 0)) for d in inside]
            known, read = (None if any(kl is None for kl, _ in parts) else sum((kl for kl, _ in parts), ZERO)), min(n for _, n in parts)
        total = lambda values: sum((values.get(d, ZERO) for d in inside), ZERO)  # noqa: E731
        b = have.get(a.id) or WaterBalance(tenant_id=tenant_id, area_id=a.id, month=month)
        if a.id not in have:
            db.add(b)
        b.days, b.days_read, b.inflow_kl = days, read, known
        b.metered_kl, b.unmetered_kl, b.unbilled_kl = total(metered), total(unmetered), total(unbilled)
        b.connections, b.billed_connections = sum(connections.get(d, 0) for d in inside), sum(billed.get(d, 0) for d in inside)
        b.loss_kl = b.loss_percent = None
        if known is not None and known > 0 and b.billed_connections:
            b.loss_kl = known - b.metered_kl - b.unmetered_kl - b.unbilled_kl
            percent = (b.loss_kl / known * 100).quantize(Decimal("0.01"))
            b.loss_percent = percent if abs(percent) < 10000 else None
        b.computed_by, b.computed_at = by, utcnow()
        out.append(b)
    await db.flush()
    return out


async def balance_dicts(db: AsyncSession, tenant_id: str, rows: Iterable[WaterBalance]) -> List[Dict[str, Any]]:
    areas = await areas_of(db, tenant_id, active=False)
    alert = Decimal(str((await get_setting(db, tenant_id, "losses.rule")).get("alertPercent", 20)))
    drives = {d.area_id: d.drive_no for d in (await db.execute(select(WaterDrive).where(WaterDrive.tenant_id == tenant_id, WaterDrive.status == "OPEN"))).scalars().all()}
    out = []
    for b in rows:
        a = areas.get(b.area_id)
        if a is None:
            continue
        missing = "NO_METER" if b.inflow_kl is None and not b.days_read else "NO_BILLS" if not b.billed_connections else None
        out.append({"area": area_brief(a), "kind": a.kind, "pressureZone": area_brief(areas.get(a.parent_id or "")), "month": b.month, "inflowKl": _kl(b.inflow_kl), "daysRead": b.days_read,
                    "days": b.days, "meteredKl": _kl(b.metered_kl), "unmeteredKl": _kl(b.unmetered_kl), "unbilledKl": _kl(b.unbilled_kl), "lossKl": _kl(b.loss_kl),
                    "lossPercent": float(b.loss_percent) if b.loss_percent is not None else None, "high": b.loss_percent is not None and b.loss_percent > alert,
                    "checkMeters": b.loss_percent is not None and b.loss_percent < 0, "missing": missing if b.loss_percent is None else None, "connections": b.connections,
                    "billedConnections": b.billed_connections, "driveNo": drives.get(b.area_id), "computedAt": b.computed_at})
    return sorted(out, key=lambda x: (x["kind"] != "DMA", x["lossPercent"] is None, -(x["lossPercent"] or 0), x["area"]["code"]))


@router.get("/balances")
async def list_balances(month: Optional[str] = Query(None), kind: str = Query("DMA", pattern="^(DMA|ZONE)$"), search: Optional[str] = Query(None),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context),
                        db: AsyncSession = Depends(get_read_db)):
    """The water balance of a month, worst first, with the city's total and the last twelve months."""
    ctx.require("losses.view")
    first = _month(month)
    done = (await db.execute(select(WaterBalance).where(WaterBalance.tenant_id == ctx.tenant_id).order_by(WaterBalance.month))).scalars().all()
    dmas = {a.id for a in (await areas_of(db, ctx.tenant_id)).values() if a.kind == "DMA"}
    by_month: Dict[str, List[WaterBalance]] = {}
    for b in done:
        by_month.setdefault(b.month, []).append(b)

    def city(rows: List[WaterBalance]) -> Dict[str, Any]:
        full = [b for b in rows if b.area_id in dmas and b.loss_kl is not None]  # only DMAs that could be worked out, on both sides
        into, lost = sum((b.inflow_kl for b in full), ZERO), sum((b.loss_kl for b in full), ZERO)
        return {"inflowKl": _kl(into), "lossKl": _kl(lost), "lossPercent": round(float(lost / into * 100), 2) if into else None, "dmas": len(full), "ofDmas": len(dmas)}

    rows = [r for r in await balance_dicts(db, ctx.tenant_id, by_month.get(first.strftime("%Y-%m"), [])) if r["kind"] == kind]
    words = (search or "").strip().lower()
    if words:
        rows = [r for r in rows if words in f"{r['area']['code']} {r['area']['name']}".lower()]
    rule = await get_setting(db, ctx.tenant_id, "losses.rule")
    return {**page(rows[skip:skip + limit], len(rows), skip, limit), "month": first.strftime("%Y-%m"), "alertPercent": rule.get("alertPercent", 20),
            "unmeteredKlPerMonth": rule.get("unmeteredKlPerMonth", {}), "city": city(by_month.get(first.strftime("%Y-%m"), [])),
            "trend": [{"month": m, **city(by_month[m])} for m in sorted(by_month)[-12:]]}


@router.get("/balances/{area_id}")
async def area_history(area_id: str, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """One area over the last twelve months worked out."""
    ctx.require("losses.view")
    a = await load_area(db, ctx, area_id)
    rows = (await db.execute(select(WaterBalance).where(WaterBalance.area_id == a.id).order_by(WaterBalance.month.desc()).limit(12))).scalars().all()
    return {"area": area_brief(a), "months": sorted(await balance_dicts(db, ctx.tenant_id, rows), key=lambda r: r["month"])}


@router.post("/balances")
async def run_balance(payload: BalanceRun, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("losses.manage")
    first = _month(payload.month)
    if first >= today().replace(day=1):
        raise bad_request("The month is not over yet.")
    rows = await compute_balances(db, ctx.tenant_id, first, ctx.username)
    if not rows:
        raise bad_request("Add the DMAs and their bulk meters first.")
    audit(db, ctx, "BALANCE_WORKED_OUT", "balance", None, None, {"month": payload.month, "areas": len(rows)})
    await db.commit()
    known = sum(1 for b in rows if b.loss_percent is not None)
    return {"message": f"{known} of {len(rows)} areas worked out", "month": payload.month, "areas": len(rows), "known": known}


async def monthly_balance_job(db: AsyncSession, tenant_id: str) -> Dict[str, Any]:
    """Each day, last month again (bills and late readings keep coming in), and one message about each DMA that loses too much."""
    if not await db.scalar(select(WaterAsset.id).where(WaterAsset.tenant_id == tenant_id, WaterAsset.kind == "BULK_METER").limit(1)):
        return {"areas": 0, "high": 0}
    rows = await balance_dicts(db, tenant_id, await compute_balances(db, tenant_id, _month(None), "system"))
    chain, high = await get_setting(db, tenant_id, "complaint.escalation"), 0
    for r in rows:
        if r["kind"] == "DMA" and r["high"] and not r["driveNo"]:
            high += 1
            await notify(db, tenant_id, recipient=chain[0] if chain else None, channel="IN_APP", template="LOSSES_HIGH", ref_no=r["area"]["code"],
                         dedupe_key=f"loss:{r['area']['id']}:{r['month']}",
                         message_en=f"{r['area']['name']} lost {r['lossPercent']:g}% of its water in {r['month']}. Start a drive to find the leaks and illegal connections.",
                         message_te=f"{r['area']['name']}లో {r['month']} నెలలో {r['lossPercent']:g}% నీరు వృథా అయింది.")
    return {"areas": len(rows), "high": high}


# ------------------------------------------------------------------------------------------------
# Leaks, bursts and illegal connections on the network
# ------------------------------------------------------------------------------------------------

async def _nearest_pipe(db: AsyncSession, tenant_id: str, lng: float, lat: float) -> Tuple[Optional[str], Optional[float]]:
    rows = (await db.execute(select(WaterAsset.id, WaterAsset.line).where(
        WaterAsset.tenant_id == tenant_id, WaterAsset.kind == "PIPE", WaterAsset.status != "RETIRED", WaterAsset.latitude.between(lat - 0.03, lat + 0.03),
        WaterAsset.longitude.between(lng - 0.03, lng + 0.03)))).all()
    best = min(((geo.line_distance_m(line, lng, lat), i) for i, line in rows if line), default=None)
    return (best[1], round(best[0], 1)) if best and best[0] <= NEAR_PIPE_M else (None, None)


async def _put_on_network(db: AsyncSession, f: WaterFault, lng: float, lat: float, ward_id: Optional[str]) -> None:
    f.latitude, f.longitude, f.ward_id = lat, lng, ward_id
    f.dma_id, f.zone_id, _ = locate(await areas_of(db, f.tenant_id), lng, lat, ward_id)
    f.pipe_id, f.pipe_distance_m = await _nearest_pipe(db, f.tenant_id, lng, lat)


async def mark_leak(db: AsyncSession, c: WaterComplaint, call: WaterCall, by: str) -> Optional[WaterFault]:
    """Keeps the network's mark in step with a complaint: a leak or burst with a place has one, anything else has none."""
    f = await db.scalar(select(WaterFault).where(WaterFault.complaint_id == c.id))
    kind = LEAKS.get(call.call_code)
    if kind is None or c.latitude is None or c.longitude is None:
        if f is not None and f.found_by == "COMPLAINT":
            await db.delete(f)
        return None
    if f is None:
        f = WaterFault(tenant_id=c.tenant_id, fault_no=await new_doc_no(db, c.tenant_id, "NF", "fault"), kind=kind, found_by="COMPLAINT", complaint_id=c.id, logged_by=by)
        db.add(f)
        await _put_on_network(db, f, c.longitude, c.latitude, c.ward_id)
    elif (f.latitude, f.longitude, f.ward_id) != (c.latitude, c.longitude, c.ward_id):
        await _put_on_network(db, f, c.longitude, c.latitude, c.ward_id)
    f.kind = kind
    await db.flush()
    return f


async def mark_illegal(db: AsyncSession, case: WaterIllegalCase, by: str) -> WaterFault:
    f = WaterFault(tenant_id=case.tenant_id, fault_no=await new_doc_no(db, case.tenant_id, "NF", "fault"), kind="ILLEGAL", found_by="COMPLAINT", illegal_case_id=case.id, logged_by=by)
    db.add(f)
    await _put_on_network(db, f, case.longitude, case.latitude, case.ward_id)
    await db.flush()
    return f


async def replace_faults(db: AsyncSession, tenant_id: str) -> None:
    """The areas or pipes changed: every mark is put on the network again, and a leak logged before the network was kept gets one."""
    for c, call in (await db.execute(select(WaterComplaint, WaterCall).join(WaterCall, WaterCall.complaint_id == WaterComplaint.id).outerjoin(
            WaterFault, WaterFault.complaint_id == WaterComplaint.id).where(WaterComplaint.tenant_id == tenant_id, WaterCall.call_code.in_(LEAKS), WaterFault.id.is_(None),
                                                                            WaterComplaint.latitude.is_not(None), WaterComplaint.status != "CLOSED"))).all():
        await mark_leak(db, c, call, "system")
    for case in (await db.execute(select(WaterIllegalCase).outerjoin(WaterFault, WaterFault.illegal_case_id == WaterIllegalCase.id).where(
            WaterIllegalCase.tenant_id == tenant_id, WaterFault.id.is_(None), WaterIllegalCase.status.in_(["REPORTED", "INSPECTED"])))).scalars().all():
        await mark_illegal(db, case, "system")
    for f in (await db.execute(select(WaterFault).where(WaterFault.tenant_id == tenant_id))).scalars().all():
        await _put_on_network(db, f, f.longitude, f.latitude, f.ward_id)


def _faults(tenant_id: str):
    return select(WaterFault, WaterComplaint, WaterIllegalCase).outerjoin(WaterComplaint, WaterComplaint.id == WaterFault.complaint_id).outerjoin(
        WaterIllegalCase, WaterIllegalCase.id == WaterFault.illegal_case_id).where(WaterFault.tenant_id == tenant_id)


STILL_OPEN = or_(WaterComplaint.status.in_(["OPEN", "IN_PROGRESS"]), WaterIllegalCase.status.in_(["REPORTED", "INSPECTED"]))


async def fault_dicts(db: AsyncSession, tenant_id: str, rows: List[Any]) -> List[Dict[str, Any]]:
    areas, (wards, _) = await areas_of(db, tenant_id, active=False), await ward_maps(db, tenant_id)
    pipes = {i: (no, name) for i, no, name in (await db.execute(select(WaterAsset.id, WaterAsset.asset_no, WaterAsset.name).where(
        WaterAsset.id.in_([f.pipe_id for f, _, _ in rows if f.pipe_id] or ["__none__"])))).all()}
    drives = dict((await db.execute(select(WaterDrive.id, WaterDrive.drive_no).where(WaterDrive.id.in_([f.drive_id for f, _, _ in rows if f.drive_id] or ["__none__"])))).all())
    now, out = utcnow(), []
    for f, c, case in rows:
        ward, pipe = wards.get(f.ward_id or "", {}), pipes.get(f.pipe_id or "")
        status = c.status if c else case.status if case else "OPEN"
        out.append({"faultNo": f.fault_no, "kind": f.kind, "foundBy": f.found_by, "status": status, "open": status in ("OPEN", "IN_PROGRESS", "REPORTED", "INSPECTED"),
                    "complaintNo": c.complaint_no if c else None, "caseNo": case.case_no if case else None, "dueAt": c.sla_due_at if c else None,
                    "late": bool(c and c.status != "CLOSED" and now > c.sla_due_at), "assignedTo": c.assigned_to if c else None,
                    "description": c.description if c else case.description if case else None, "address": c.address if c else case.address if case else None,
                    "latitude": f.latitude, "longitude": f.longitude, "wardNumber": ward.get("wardNumber"), "wardName": ward.get("wardName"),
                    "dma": area_brief(areas.get(f.dma_id or "")), "pipe": {"assetNo": pipe[0], "name": pipe[1], "distanceM": f.pipe_distance_m} if pipe else None,
                    "driveNo": drives.get(f.drive_id or ""), "loggedBy": f.logged_by, "loggedAt": f.logged_at, "closedAt": c.closed_at if c else case.closed_at if case else None})
    return out


async def open_fault_points(db: AsyncSession, tenant_id: str) -> List[Dict[str, Any]]:
    return await fault_dicts(db, tenant_id, (await db.execute(_faults(tenant_id).where(STILL_OPEN).order_by(WaterFault.logged_at.desc()).limit(1000))).all())


@router.get("/faults")
async def list_faults(kind: Optional[str] = Query(None), state: Optional[str] = Query(None, pattern="^(OPEN|DONE)$"), area_id: Optional[str] = Query(None, alias="areaId"),
                      drive_no: Optional[str] = Query(None, alias="driveNo"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                      limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("losses.view")
    F = WaterFault
    stmt = _faults(ctx.tenant_id).where(ctx.ward_filter(F.ward_id))
    if kind:
        stmt = stmt.where(F.kind == kind.upper())
    if state:
        stmt = stmt.where(STILL_OPEN if state == "OPEN" else or_(WaterComplaint.status == "CLOSED", WaterIllegalCase.status.in_(["REGULARISED", "DISCONNECTED", "CLOSED_NO_ISSUE"])))
    if area_id:
        stmt = stmt.where(or_(F.dma_id == area_id, F.zone_id == area_id))
    if drive_no:
        stmt = stmt.where(F.drive_id == select(WaterDrive.id).where(WaterDrive.tenant_id == ctx.tenant_id, WaterDrive.drive_no == drive_no.strip().upper()).scalar_subquery())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(F.fault_no.ilike(like), WaterComplaint.complaint_no.ilike(like), WaterComplaint.description.ilike(like), WaterComplaint.address.ilike(like),
                              WaterIllegalCase.case_no.ilike(like), WaterIllegalCase.address.ilike(like), WaterIllegalCase.description.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(F.logged_at.desc()), skip, limit)
    return page(await fault_dicts(db, ctx.tenant_id, list(rows)), total, skip, limit)


@router.post("/faults", status_code=201)
async def add_fault(payload: FaultIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Found in the field: a leak or burst goes to a crew at once, an illegal connection becomes a case."""
    ctx.require("losses.record")
    from .calls import call_of, call_types, load_complaint, log_complaint, usual_type
    from .complaints import open_illegal_case
    drive = None
    if payload.drive_no:
        drive = await _load_drive(db, ctx, payload.drive_no)
        if drive.status != "OPEN":
            raise bad_request(f"{drive.drive_no} is over.")
    ward_id = payload.ward_id or await ward_at(db, ctx.tenant_id, payload.longitude, payload.latitude)
    ward = await db.scalar(select(Ward).where(Ward.id == (ward_id or ""), Ward.tenant_id == ctx.tenant_id))
    if ward is None:
        raise bad_request("Choose the ward: the place is not inside any ward on the map.")
    ctx.ensure_scope(ward.id)
    words = " ".join(payload.description.split())
    if payload.kind == "ILLEGAL":
        if not payload.photo_ref:
            raise bad_request("Take a photo of the illegal connection.")
        _, f = await open_illegal_case(db, ctx, ward_id=ward.id, address=payload.address, description=words, lat=payload.latitude, lng=payload.longitude,
                                    photo_ref=payload.photo_ref, source="STAFF")
    elif payload.complaint_no:
        c = await load_complaint(db, ctx, payload.complaint_no)
        call = await call_of(db, c)
        if c.status == "CLOSED" or call.call_code not in LEAKS:
            raise bad_request(f"{c.complaint_no} is not an open complaint about a leak or burst.")
        if c.latitude is None:
            c.latitude, c.longitude = payload.latitude, payload.longitude
        f = await mark_leak(db, c, call, ctx.username)
    else:
        types = await call_types(db, ctx.tenant_id)
        code = next(k for k, v in LEAKS.items() if v == payload.kind)
        kind = types.get(code) or usual_type(types, "LEAK")
        c, call = await log_complaint(db, ctx, kind=kind, complaint_type="LEAK", source="FIELD", ward=ward, description=words, address=payload.address, lat=payload.latitude,
                                      lng=payload.longitude, photo_ref=payload.photo_ref)
        f = await mark_leak(db, c, call, ctx.username)
        if f is None:
            raise bad_request("The call-for-service list has no line for a leak. Turn it on there first.")
    f.found_by = "DRIVE" if drive else "SURVEY" if not payload.complaint_no else f.found_by
    f.drive_id = drive.id if drive else f.drive_id
    if payload.pipe_no:
        pipe = await load_asset(db, ctx, payload.pipe_no, "PIPE")
        f.pipe_id, f.pipe_distance_m = pipe.id, round(geo.line_distance_m(pipe.line, f.longitude, f.latitude), 1)
    audit(db, ctx, "FAULT_LOGGED", "fault", f.id, None, {"faultNo": f.fault_no, "kind": f.kind, "driveNo": payload.drive_no})
    await db.commit()
    row = (await db.execute(_faults(ctx.tenant_id).where(WaterFault.id == f.id))).all()
    return (await fault_dicts(db, ctx.tenant_id, row))[0]


# ------------------------------------------------------------------------------------------------
# Drives
# ------------------------------------------------------------------------------------------------

async def _load_drive(db: AsyncSession, ctx: WaterContext, drive_no: str) -> WaterDrive:
    d = await db.scalar(select(WaterDrive).where(WaterDrive.tenant_id == ctx.tenant_id, WaterDrive.drive_no == drive_no.strip().upper()))
    if d is None:
        raise not_found(f"Drive {drive_no} not found.")
    return d


async def _drive_dicts(db: AsyncSession, tenant_id: str, rows: List[WaterDrive]) -> List[Dict[str, Any]]:
    areas = await areas_of(db, tenant_id, active=False)
    crews = dict((await db.execute(select(WaterCrew.id, WaterCrew.name).where(WaterCrew.tenant_id == tenant_id))).all())
    found: Dict[str, Dict[str, int]] = {}
    for drive_id, kind, n in (await db.execute(select(WaterFault.drive_id, WaterFault.kind, func.count()).where(WaterFault.drive_id.in_([d.id for d in rows] or ["__none__"]))
                                               .group_by(WaterFault.drive_id, WaterFault.kind))).all():
        found.setdefault(drive_id, {})[kind] = n
    return [{"driveNo": d.drive_no, "area": area_brief(areas.get(d.area_id)), "month": d.month, "lossPercent": float(d.loss_percent) if d.loss_percent is not None else None,
             "crewId": d.crew_id, "crewName": crews.get(d.crew_id or ""), "dueOn": d.due_on, "late": d.status == "OPEN" and today() > d.due_on, "note": d.note, "status": d.status,
             "findings": d.findings, "leaks": found.get(d.id, {}).get("LEAK", 0) + found.get(d.id, {}).get("BURST", 0), "illegal": found.get(d.id, {}).get("ILLEGAL", 0),
             "startedBy": d.started_by, "startedAt": d.started_at, "doneBy": d.done_by, "doneAt": d.done_at} for d in rows]


@router.get("/drives")
async def list_drives(status: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("losses.view")
    stmt = select(WaterDrive).join(WaterArea, WaterArea.id == WaterDrive.area_id).where(WaterDrive.tenant_id == ctx.tenant_id)
    if status:
        stmt = stmt.where(WaterDrive.status == status.upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterDrive.drive_no.ilike(like), WaterArea.name.ilike(like), WaterArea.code.ilike(like)))
    rows, total = await paginate(db, stmt.order_by((WaterDrive.status == "OPEN").desc(), WaterDrive.started_at.desc()), skip, limit)
    return page(await _drive_dicts(db, ctx.tenant_id, [d for (d,) in rows]), total, skip, limit)


@router.post("/drives", status_code=201)
async def start_drive(payload: DriveIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("losses.manage")
    a = await load_area(db, ctx, payload.area_id)
    if a.kind != "DMA":
        raise bad_request("A drive searches one DMA.")
    open_no = await db.scalar(select(WaterDrive.drive_no).where(WaterDrive.area_id == a.id, WaterDrive.status == "OPEN"))
    if open_no:
        raise bad_request(f"{open_no} is already searching {a.name}.")
    crew = None
    if payload.crew_id:
        crew = await db.scalar(select(WaterCrew).where(WaterCrew.id == payload.crew_id, WaterCrew.tenant_id == ctx.tenant_id, WaterCrew.is_active.is_(True)))
        if crew is None:
            raise bad_request("Choose the crew from the list.")
    due = payload.due_on or today() + datetime.timedelta(days=int((await get_setting(db, ctx.tenant_id, "losses.rule")).get("driveDays", 15)))
    if due < today():
        raise bad_request("Give a day from today on by which the search is done.")
    b = await db.scalar(select(WaterBalance).where(WaterBalance.area_id == a.id, WaterBalance.month == payload.month)) if payload.month else None
    d = WaterDrive(tenant_id=ctx.tenant_id, drive_no=await new_doc_no(db, ctx.tenant_id, "LD", "drive"), area_id=a.id, month=payload.month, loss_percent=b.loss_percent if b else None,
                   crew_id=crew.id if crew else None, due_on=due, note=(payload.note or "").strip() or None, status="OPEN", started_by=ctx.username)
    db.add(d)
    await db.flush()
    if crew:
        await notify(db, ctx.tenant_id, recipient=crew.lead_username, channel="IN_APP", template="DRIVE_STARTED", ref_no=d.drive_no,
                     message_en=f"Search {a.name} for leaks and illegal connections by {due:%d-%m-%Y}. Log each one under {d.drive_no}.",
                     message_te=f"{a.name}లో లీకేజీలు, అక్రమ కనెక్షన్లు {due:%d-%m-%Y} లోపు గుర్తించండి ({d.drive_no}).")
    audit(db, ctx, "DRIVE_STARTED", "drive", d.id, None, {"driveNo": d.drive_no, "area": a.code})
    await db.commit()
    return (await _drive_dicts(db, ctx.tenant_id, [d]))[0]


@router.post("/drives/{drive_no}/done")
async def finish_drive(drive_no: str, payload: DriveDone, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("losses.record")
    d = await _load_drive(db, ctx, drive_no)
    if d.status != "OPEN":
        raise bad_request(f"{d.drive_no} is already over.")
    d.status, d.findings, d.done_by, d.done_at = "DONE", payload.findings.strip(), ctx.username, utcnow()
    audit(db, ctx, "DRIVE_DONE", "drive", d.id, None, payload.model_dump())
    await db.commit()
    return (await _drive_dicts(db, ctx.tenant_id, [d]))[0]

"""
Ward by ward (SRS TPL-FR-006): schools, clinics, parks and markets against the number of people, how closely people live, how much of the land is built on,
and what is being built. Changes of land use are those the city permitted; finding others needs satellite images, which are not connected.
"""
import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import today
from app.db.bpm_models import BpmApplication
from app.db.gis_models import GisFeature, GisGeometry
from app.db.ptx_models import PtxFloor, PtxProperty
from app.db.session import get_read_db
from app.db.tpl_land_models import TplPlot
from app.db.tpl_models import TplCase
from app.db.uch_place_models import UchSpace

from .cases import FLOWS
from .common import TplContext, get_setting, tpl_context, wards_of

router = APIRouter()
SQFT_PER_SQM, SQFT_PER_SQYD = Decimal("10.7639"), Decimal(9)
#: a permission that was given, whatever became of it later
PERMITTED = ("APPROVED", "CONSTRUCTION", "OC_ISSUED")
Place = Dict[str, Any]


def needed(people: int, per_one: float) -> int:
    """How many a ward should have: to the nearest whole one."""
    return int(people / per_one + 0.5) if per_one > 0 else 0


async def places_of(db: AsyncSession, tenant_id: str) -> List[Place]:
    """Schools, clinics and markets on the City Map; parks from User Charges, the City Map, and open spaces layouts have given to the city."""
    F, S, P = GisFeature, UchSpace, TplPlot
    out: List[Place] = []

    def add(code: str, name: Optional[str], at: Optional[Tuple[float, float]], ward_id: Optional[str] = None, approximate: bool = True) -> None:
        if at is not None and None not in at:
            out.append({"code": code, "name": name or "Not named", "longitude": at[0], "latitude": at[1], "wardId": ward_id, "approximate": approximate})

    for f in (await db.execute(select(F).where(F.tenant_id == tenant_id, F.layer == "PLACE").order_by(F.name, F.feature_key))).scalars().all():
        add(f.kind or "", f.name, geo.middle(f.geometry), None, f.is_approximate)
    for s in (await db.execute(select(S).where(S.tenant_id == tenant_id, S.kind == "PARK", S.is_active.is_(True)).order_by(S.name))).scalars().all():
        add("PARK", s.name, (s.longitude, s.latitude), s.ward_id, False)
    for p, c in (await db.execute(select(P, TplCase).join(TplCase, (TplCase.case_no == P.case_no) & (TplCase.tenant_id == P.tenant_id)).where(P.tenant_id == tenant_id, P.kind == "OPEN_SPACE", P.deed_on.is_not(None)).order_by(P.case_no, P.plot_no))).all():
        add("PARK", f"Open space, {c.title}", geo.middle(p.geometry) if p.geometry else (c.longitude, c.latitude), c.ward_id, c.is_approximate)
    return out


async def _homes(db: AsyncSession, tenant_id: str) -> Tuple[Dict[Optional[str], List[Any]], Dict[Optional[str], Tuple[Decimal, Decimal]]]:
    """ward -> the homes on the tax roll with their places, and ward -> (built, site) in sq m where both are on record."""
    P, F = PtxProperty, PtxFloor
    built = {pid: (Decimal(str(area or 0)), bool(homes)) for pid, area, homes in (await db.execute(select(F.property_id, func.sum(F.builtup_sqft), func.count().filter(F.usage_code == "RESIDENTIAL")).where(
        F.tenant_id == tenant_id, F.is_current.is_(True)).group_by(F.property_id))).all()}
    homes: Dict[Optional[str], List[Any]] = defaultdict(list)
    used: Dict[Optional[str], List[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for pid, ward, lat, lng, site in (await db.execute(select(P.id, P.ward_id, P.latitude, P.longitude, P.site_area_sqyd).where(P.tenant_id == tenant_id, P.status == "ACTIVE"))).all():
        area, lived_in = built.get(pid, (Decimal(0), False))
        if lived_in:
            homes[ward].append((lng, lat))
        if site and area:
            used[ward][0] += area / SQFT_PER_SQM
            used[ward][1] += Decimal(str(site)) * SQFT_PER_SQYD / SQFT_PER_SQM
    return homes, {w: (a, b) for w, (a, b) in used.items()}


@router.get("/wards")
async def ward_analysis(months: int = Query(12, ge=1, le=36), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """Every ward against what the city says a ward should have."""
    ctx.require("report.view")
    t, C, B = ctx.tenant_id, TplCase, BpmApplication
    since = today() - datetime.timedelta(days=round(months * 30.44))
    norms, people = await get_setting(db, t, "norms"), await get_setting(db, t, "people")
    wards, places = await wards_of(db, t), await places_of(db, t)
    homes, used = await _homes(db, t)
    shapes = {g.ref_id: g for g in (await db.execute(select(GisGeometry).where(GisGeometry.tenant_id == t, GisGeometry.kind == "WARD"))).scalars().all()}
    for p in places:
        if p["wardId"] is None:
            p["wardId"] = next((w for w, g in shapes.items() if geo.contains(g.geometry, p["longitude"], p["latitude"])), None)
    permits: Dict[int, List[float]] = defaultdict(lambda: [0, 0.0])
    for number, built in (await db.execute(select(B.ward_no, B.built_up_sqm).where(B.tenant_id == t, B.status.in_(PERMITTED), B.approved_at >= since))).all():
        permits[number][0] += 1
        permits[number][1] += built or 0
    work: Dict[Optional[str], Dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for kind, ward, closed, issued, opened, area in (await db.execute(select(C.kind, C.ward_id, C.closed_on, C.issued_on, C.opened_on, C.area_sqm).where(C.tenant_id == t, C.opened_on.is_not(None)))).all():
        if kind == "LAND_USE" and issued and issued >= since:
            work[ward]["changedSqm"] += area or 0
            work[ward]["changed"] += 1
        elif kind == "LAYOUT" and issued and issued >= since:
            work[ward]["layouts"] += 1
        elif FLOWS[kind].group == "ENFORCE" and opened >= since:
            work[ward]["violations"] += 1

    out = []
    for w in sorted(wards.values(), key=lambda w: w.ward_number):
        counted = (people.get("wards") or {}).get(str(w.ward_number))
        spots, g = homes.get(w.id, []), shapes.get(w.id)
        n = int(counted) if counted else round(len(spots) * float(people["perHome"]))
        ha = geo.area_m2(g.geometry) / 10000 if g is not None else None
        placed = [s for s in spots if None not in s]
        rows = []
        for norm in norms:
            near = [p for p in places if p["code"] == norm["code"]]
            have, need = sum(p["wardId"] == w.id for p in near), needed(n, norm["peoplePerOne"])
            reached = sum(any(geo.distance_m(s, (p["longitude"], p["latitude"])) <= norm["withinM"] for p in near) for s in placed)
            rows.append({"code": norm["code"], "name": norm["name"], "have": have, "need": need, "short": max(0, need - have), "withinM": norm["withinM"], "reachedPercent": round(reached * 100 / len(placed)) if placed else None})
        built, site = used.get(w.id, (Decimal(0), Decimal(0)))
        given, more = permits.get(w.ward_number, [0, 0.0]), work.get(w.id, {})
        out.append({
            "wardId": w.id, "wardNumber": w.ward_number, "wardName": w.ward_name, "people": n, "counted": bool(counted), "homes": len(spots), "areaHa": round(ha, 1) if ha else None, "perHa": round(n / ha) if ha else None, "amenities": rows, "short": sum(r["short"] for r in rows),
            "farUsed": round(float(built / site), 2) if site else None, "permits": given[0], "permitSqm": round(given[1]), "layouts": int(more.get("layouts", 0)), "violations": int(more.get("violations", 0)), "changed": int(more.get("changed", 0)), "changedSqm": round(more.get("changedSqm", 0)),
            "geometry": g.geometry if g is not None else None, "approximate": bool(g.is_approximate) if g is not None else True,
        })
    numbers = {w.id: w.ward_number for w in wards.values()}
    codes = {n["code"] for n in norms}
    return {"since": since, "months": months, "norms": norms, "peopleSource": people.get("source"), "wards": out, "places": [{**{k: v for k, v in p.items() if k != "wardId"}, "wardNumber": numbers.get(p["wardId"])} for p in places if p["code"] in codes],
            "totals": {"people": sum(w["people"] for w in out), "short": sum(w["short"] for w in out), "permits": sum(w["permits"] for w in out), "permitSqm": sum(w["permitSqm"] for w in out), "changedSqm": sum(w["changedSqm"] for w in out)}}

"""
Oversight (TRL-T20): how much of the city holds a licence, ward by ward, by trade and by road width, for the Commissioner's
home and the Reports screen, with a CSV of each table.

The licensed share sets the licences in force against every trade the city knows of: those in force, those not renewed or
suspended, and places that enough other records say are trading without a licence. The threshold for "enough", the share the
city counts as good, and how many wards the Commissioner's home shows are settings.
"""
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, loads, not_found, page, today
from app.core.trl_calc import band_labels, licence_year_of, rupees, year_label, year_start
from app.db.models import Ward
from app.db.session import get_read_db
from app.db.trl_models import (TrlApplication, TrlEstablishment, TrlInspection, TrlLicenceYear, TrlRoadCheck, TrlSuspect, TrlTradeCategory,
                               TrlTradeClass)

from .common import TrlContext, get_setting, person_name, trl_context
from .fees import schedule_on
from .field import inspector_for
from .renewals import _late_now

router = APIRouter()

#: Places still being followed up; closed and licensed ones are no longer "likely unlicensed".
OPEN_SUSPECTS = ("NEW", "IN_DRIVE", "NOTICE")
BY = ("ward", "class", "trade", "road")


def _blank() -> Dict[str, Any]:
    return {"inForce": 0, "notRenewed": 0, "suspended": 0, "closed": 0, "newThisYear": 0, "likely": 0, "fees": Decimal(0), "owedFee": Decimal(0)}


def _finish(row: Dict[str, Any], good: int, late_pct: int) -> Dict[str, Any]:
    """Adds the share and what the trades not renewed owe today, and turns money into numbers for JSON."""
    known = row["inForce"] + row["notRenewed"] + row["suspended"] + row["likely"]
    share = round(row["inForce"] * 100 / known) if known else None
    out = {k: v for k, v in row.items() if k != "owedFee"}
    out.update(known=known, share=share, low=share is not None and share < good, fees=float(row["fees"]),
               owed=float(rupees(row["owedFee"] * (100 + late_pct) / 100)))
    return out


async def _tally(db: AsyncSession, tenant_id: str, key) -> Dict[Any, Dict[str, Any]]:
    """Trades by `key` (a column of the trade or its trade), counted by status, with this year's fees and the fees not renewed."""
    E, Y, C = TrlEstablishment, TrlLicenceYear, TrlTradeCategory
    year = licence_year_of(today())
    rows = (await db.execute(
        select(key, E.status, func.count(E.id), func.coalesce(func.sum(Y.paid), 0), func.sum(case((Y.outcome == "NEW", 1), else_=0)),
               func.coalesce(func.sum(case((E.status == "NOT_RENEWED", Y.fee), else_=0)), 0))
        .join(C, C.id == E.category_id).outerjoin(Y, and_(Y.establishment_id == E.id, Y.year == year))
        .where(E.tenant_id == tenant_id).group_by(key, E.status))).all()
    out: Dict[Any, Dict[str, Any]] = {}
    field = {"IN_FORCE": "inForce", "NOT_RENEWED": "notRenewed", "SUSPENDED": "suspended", "CLOSED": "closed", "CANCELLED": "closed"}
    for k, status, n, paid, new, owed in rows:
        r = out.setdefault(k, _blank())
        if status in field:
            r[field[status]] += n
        r["newThisYear"] += int(new or 0)
        r["fees"] += Decimal(str(paid or 0))
        r["owedFee"] += Decimal(str(owed or 0))
    return out


async def _likely(db: AsyncSession, tenant_id: str, key, likely_at: int) -> Dict[Any, int]:
    """Places still open that at least `likely_at` records say are trading, by `key` (a column of the place or its trade)."""
    S, C = TrlSuspect, TrlTradeCategory
    rows = (await db.execute(select(key, func.count(S.id)).outerjoin(C, C.id == S.category_id)
                             .where(S.tenant_id == tenant_id, S.status.in_(OPEN_SUSPECTS), S.score >= likely_at).group_by(key))).all()
    return {k: n for k, n in rows}


async def _settings(db: AsyncSession, tenant_id: str) -> Tuple[Dict[str, Any], int]:
    s = await get_setting(db, tenant_id, "reports")
    return s, await _late_now(db, tenant_id, licence_year_of(today()), today())


def _note(s: Dict[str, Any]) -> str:
    n = int(s.get("likelyAt") or 2)
    return (f"Licensed share sets the licences in force against every trade the city knows of: those in force, those not renewed "
            f"or suspended, and places {n} or more other records say are trading without a licence.")


# ------------------------------------------------------------------------------------------------
# By ward
# ------------------------------------------------------------------------------------------------

async def ward_rows(db: AsyncSession, tenant_id: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Every ward with a trade or a place found, lowest licensed share first; and the settings used."""
    s, pct = await _settings(db, tenant_id)
    good, likely_at = int(s.get("goodSharePercent") or 85), int(s.get("likelyAt") or 2)
    tally = await _tally(db, tenant_id, TrlEstablishment.ward_id)
    for ward_id, n in (await _likely(db, tenant_id, TrlSuspect.ward_id, likely_at)).items():
        tally.setdefault(ward_id, _blank())["likely"] = n
    wards = {w.id: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == tenant_id))).scalars().all()}
    rows = []
    for ward_id, r in tally.items():
        w = wards.get(ward_id)
        if w is None:
            continue
        rows.append({"wardId": ward_id, "number": w.ward_number, "name": w.ward_name, **_finish(r, good, pct)})
    rows.sort(key=lambda r: (r["share"] is None, r["share"] if r["share"] is not None else 0, r["number"] or 0))
    return rows, s


def _total(rows: List[Dict[str, Any]], good: int) -> Dict[str, Any]:
    keys = ("inForce", "notRenewed", "suspended", "closed", "newThisYear", "likely", "known")
    t: Dict[str, Any] = {k: sum(r[k] for r in rows) for k in keys}
    t["fees"] = float(sum(Decimal(str(r["fees"])) for r in rows))
    t["owed"] = float(sum(Decimal(str(r["owed"])) for r in rows))
    t["share"] = round(t["inForce"] * 100 / t["known"]) if t["known"] else None
    t["low"] = t["share"] is not None and t["share"] < good
    return t


@router.get("/reports/city")
async def city(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The whole city in one answer: its licensed share, the lowest ward, this year's fees, and the wards for the home's tiles."""
    ctx.require("reports.view")
    rows, s = await ward_rows(db, ctx.tenant_id)
    good = int(s.get("goodSharePercent") or 85)
    now = today()
    late_apps = await db.scalar(select(func.count(TrlApplication.id)).where(TrlApplication.tenant_id == ctx.tenant_id,
                                                                            TrlApplication.status == "WITH_DESK", TrlApplication.due_on < now)) or 0
    with_share = [r for r in rows if r["share"] is not None]
    show = int(s.get("homeWards") or 12)
    return {"yearLabel": year_label(licence_year_of(now)), "today": now, "goodShare": good, "likelyAt": int(s.get("likelyAt") or 2),
            "total": _total(rows, good), "lowest": with_share[0] if with_share else None, "belowGood": sum(1 for r in with_share if r["low"]),
            "wardCount": len(rows), "wards": rows[:show], "applicationsLate": late_apps,
            "latePercentNow": (await _settings(db, ctx.tenant_id))[1], "note": _note(s)}


@router.get("/reports/wards")
async def by_ward(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                  ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Every ward, lowest licensed share first: licences in force, not renewed, places likely unlicensed, and this year's fees."""
    ctx.require("reports.view")
    rows, _ = await ward_rows(db, ctx.tenant_id)
    if search and search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in (r["name"] or "").lower() or q in f"ward {r['number']}" or q == str(r["number"])]
    return page(rows[skip:skip + limit], len(rows), skip, limit)


@router.get("/reports/wards/{ward_id}")
async def ward_detail(ward_id: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """One ward: its figures, the inspector whose beat it is, and the inspections due there within the week."""
    ctx.require("reports.view")
    ward = await db.scalar(select(Ward).where(Ward.id == ward_id, Ward.tenant_id == ctx.tenant_id))
    if ward is None:
        raise not_found("No such ward in this city.")
    rows, s = await ward_rows(db, ctx.tenant_id)
    row = next((r for r in rows if r["wardId"] == ward_id), None)
    if row is None:
        row = {"wardId": ward.id, "number": ward.ward_number, "name": ward.ward_name, **_finish(_blank(), int(s.get("goodSharePercent") or 85), 0)}
    insp = await get_setting(db, ctx.tenant_id, "inspection")
    now = today()
    week_end = now.fromordinal(now.toordinal() + int(insp.get("weekDays") or 7) - 1)
    due = await db.scalar(select(func.count(TrlInspection.id)).where(TrlInspection.tenant_id == ctx.tenant_id, TrlInspection.ward_id == ward_id,
                                                                     TrlInspection.status == "DUE", TrlInspection.due_on <= week_end)) or 0
    overdue = await db.scalar(select(func.count(TrlInspection.id)).where(TrlInspection.tenant_id == ctx.tenant_id, TrlInspection.ward_id == ward_id,
                                                                         TrlInspection.status == "DUE", TrlInspection.due_on < now)) or 0
    who = await inspector_for(db, ctx.tenant_id, ward_id)
    return {**row, "inspector": await person_name(db, who) if who else None, "inspectionsDue": due, "inspectionsOverdue": overdue,
            "goodShare": int(s.get("goodSharePercent") or 85), "note": _note(s)}


# ------------------------------------------------------------------------------------------------
# By trade, and by road width
# ------------------------------------------------------------------------------------------------

async def trade_rows(db: AsyncSession, tenant_id: str, by: str) -> List[Dict[str, Any]]:
    """By fee class, or by each trade, in the order the city lists them."""
    s, pct = await _settings(db, tenant_id)
    good, likely_at = int(s.get("goodSharePercent") or 85), int(s.get("likelyAt") or 2)
    C = TrlTradeCategory
    key = C.class_code if by == "class" else C.id
    tally = await _tally(db, tenant_id, key)
    for k, n in (await _likely(db, tenant_id, key, likely_at)).items():
        if k is not None:
            tally.setdefault(k, _blank())["likely"] = n
    classes = {c.code: c for c in (await db.execute(select(TrlTradeClass).where(TrlTradeClass.tenant_id == tenant_id))).scalars().all()}
    rows: List[Dict[str, Any]] = []
    if by == "class":
        for code, c in sorted(classes.items(), key=lambda kv: (kv[1].display_order, kv[0])):
            if code in tally:
                rows.append({"key": code, "code": code, "name": c.name, "examples": c.examples, **_finish(tally[code], good, pct)})
        return rows
    cats = (await db.execute(select(C).where(C.tenant_id == tenant_id).order_by(C.class_code, C.display_order, C.name))).scalars().all()
    for cat in cats:
        if cat.id in tally:
            cls = classes.get(cat.class_code)
            rows.append({"key": cat.id, "code": cat.class_code, "name": cat.name, "className": cls.name if cls else cat.class_code,
                         "risk": cat.risk, **_finish(tally[cat.id], good, pct)})
    return rows


@router.get("/reports/trades")
async def by_trade(by: str = Query("class"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                   ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Licences by fee class (by=class) or by each trade (by=trade): in force, not renewed, likely unlicensed, new, and fees."""
    ctx.require("reports.view")
    if by not in ("class", "trade"):
        raise bad_request("Show trades by class or by trade.")
    rows = await trade_rows(db, ctx.tenant_id, by)
    if search and search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in r["name"].lower() or q in (r.get("className") or "").lower() or q == r["code"].lower()]
    return page(rows[skip:skip + limit], len(rows), skip, limit)


async def road_rows(db: AsyncSession, tenant_id: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Trades by the road-width band of the fee schedule in force, narrowest roads first."""
    s, pct = await _settings(db, tenant_id)
    good = int(s.get("goodSharePercent") or 85)
    schedule = await schedule_on(db, tenant_id, year_start(licence_year_of(today())))
    rules = loads(schedule.rules_json, {}) if schedule else {}
    bands = rules.get("roadBands") or [{"upTo": None}]
    labels = band_labels({"roadBands": bands})
    tops = [b.get("upTo") for b in bands]
    tally = await _tally(db, tenant_id, TrlEstablishment.road_width_ft)
    out = [_blank() for _ in bands]
    for width, r in tally.items():
        i = next((n for n, top in enumerate(tops) if top is None or (width or 0) <= top), len(tops) - 1)
        for k, v in r.items():
            out[i][k] += v
    rows = []
    for i, r in enumerate(out):
        f = _finish(r, good, pct)
        paying = r["inForce"]
        f.update(key=str(i), name=labels[i], averageFee=float(rupees(r["fees"] / paying)) if paying else 0.0)
        rows.append(f)
    return rows, labels


@router.get("/reports/roads")
async def by_road(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Trades by road width, in the bands that set the fee: in force, not renewed, the share, and the average fee paid."""
    ctx.require("reports.view")
    rows, _ = await road_rows(db, ctx.tenant_id)
    s = await get_setting(db, ctx.tenant_id, "reports")
    return {"items": rows, "total": len(rows), "skip": 0, "limit": len(rows),
            "note": "Places found without a licence are not counted here, as their road width is not yet measured. " + _note(s)}


# ------------------------------------------------------------------------------------------------
# Download
# ------------------------------------------------------------------------------------------------

@router.get("/reports/export")
async def export(by: str = Query("ward"), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The table of one report as CSV, with the year and the rule for the licensed share above it."""
    ctx.require("reports.view")
    if by not in BY:
        raise bad_request("Download the report by ward, class, trade or road.")
    from app.api.v1.fin.common import csv_response
    s = await get_setting(db, ctx.tenant_id, "reports")
    now = today()
    notes = [f"Trade licences, {year_label(licence_year_of(now))}, as on {now:%d %b %Y}", _note(s)]
    tail = ["Licences in force", "Not renewed", "Suspended", "Likely unlicensed", "Licensed share %", "New this year", "Fees this year (Rs)",
            "Owed by trades not renewed (Rs)"]

    def nums(r: Dict[str, Any]) -> List[Any]:
        return [r["inForce"], r["notRenewed"], r["suspended"], r["likely"], "" if r["share"] is None else r["share"], r["newThisYear"],
                r["fees"], r["owed"]]

    if by == "ward":
        rows, _ = await ward_rows(db, ctx.tenant_id)
        return csv_response(f"trade-licences-by-ward-{now:%Y%m%d}.csv", ["Ward", "Ward name", *tail],
                            [[r["number"], r["name"], *nums(r)] for r in rows], notes)
    if by in ("class", "trade"):
        rows = await trade_rows(db, ctx.tenant_id, by)
        if by == "class":
            return csv_response(f"trade-licences-by-class-{now:%Y%m%d}.csv", ["Class", "Class name", *tail],
                                [[r["code"], r["name"], *nums(r)] for r in rows], notes)
        return csv_response(f"trade-licences-by-trade-{now:%Y%m%d}.csv", ["Trade", "Class", "Risk", *tail],
                            [[r["name"], r["className"], r["risk"].title(), *nums(r)] for r in rows], notes)
    rows, _ = await road_rows(db, ctx.tenant_id)
    notes.append("Places found without a licence are not counted by road, as their road width is not yet measured.")
    return csv_response(f"trade-licences-by-road-{now:%Y%m%d}.csv", ["Road width", *tail, "Average fee (Rs)"],
                        [[r["name"], *nums(r), r["averageFee"]] for r in rows], notes)


# ------------------------------------------------------------------------------------------------
# Road widths for Town Planning (GIS phase G3)
# ------------------------------------------------------------------------------------------------

async def _road_gaps(db: AsyncSession, tenant_id: str, search: Optional[str]) -> List[Dict[str, Any]]:
    """Roads measured at a trade where the width differs from what was given or what the map shows, newest first."""
    R = TrlRoadCheck
    rows = (await db.execute(select(R, Ward.ward_number, Ward.ward_name).outerjoin(Ward, Ward.id == R.ward_id)
                             .where(R.tenant_id == tenant_id, R.measured_ft.is_not(None)).order_by(R.measured_on.desc(), R.ref_no))).all()
    out = []
    for r, number, name in rows:
        differs_given = r.typed_ft is not None and abs(r.measured_ft - r.typed_ft) >= 1
        differs_map = r.map_ft is not None and abs(r.measured_ft - r.map_ft) >= 1
        if differs_given or differs_map:
            out.append({"ref": r.ref_no, "kind": r.ref_kind, "road": r.road_name, "wardNumber": number, "wardName": name,
                        "givenFt": r.typed_ft, "mapFt": r.map_ft, "mapApproximate": r.map_approximate, "measuredFt": r.measured_ft,
                        "measuredOn": r.measured_on, "measuredBy": await person_name(db, r.measured_by),
                        "differsFrom": "both" if differs_given and differs_map else "map" if differs_map else "given"})
    if search and search.strip():
        q = search.strip().lower()
        out = [x for x in out if q in f"{x['road'] or ''} {x['ref']} {x['wardName'] or ''}".lower()]
    return out


@router.get("/reports/road-widths")
async def road_widths(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The differences found between the road widths measured, given and mapped. Search a road, ward or number."""
    ctx.require("reports.view")
    rows = await _road_gaps(db, ctx.tenant_id, search)
    return page(rows[skip:skip + limit], len(rows), skip, limit)


@router.get("/reports/road-widths/export")
async def road_widths_export(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The same list as CSV, to send to Town Planning."""
    ctx.require("reports.view")
    from app.api.v1.fin.common import csv_response
    now = today()
    rows = await _road_gaps(db, ctx.tenant_id, None)
    return csv_response(f"road-widths-{now:%Y%m%d}.csv",
                        ["Road", "Ward", "Given (ft)", "On the map (ft)", "Map is approximate", "Measured (ft)", "Measured on", "Measured by", "Number"],
                        [[r["road"] or "", r["wardNumber"], r["givenFt"] or "", r["mapFt"] or "", "Yes" if r["mapApproximate"] else "No",
                          r["measuredFt"], r["measuredOn"], r["measuredBy"], r["ref"]] for r in rows],
                        [f"Road widths measured at trade premises that differ, as on {now:%d %b %Y}"])


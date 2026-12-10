"""
Unlicensed and expired trades on the map (GIS phase G2, docs/TRL_GIS_PLAN.md): a drive picked on the map, and what is near an
officer standing in the street.

- POST   /drives/from-map                    the places that may be unlicensed and the licences not renewed inside a drawn
                                             area or some wards; with dryRun false they go into this month's drive
- GET    /drives/current/lapsed              the licences not renewed picked into this month's drive
- DELETE /drives/current/lapsed/{licenceNo}  takes a licence not renewed out of the drive, until the drive is sent
- GET    /map/near                           visits due, licences not renewed and places that may be unlicensed within reach
                                             of a point, nearest first

A drive still being planned takes them in with the places picked from the unlicensed list; a drive already sent gets them as
extra visits on the inspectors' phones. A selection larger than the setting `drive.fromMapMax` takes the strongest cases and
the highest unpaid fees first.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, conflict, page, paginate, today
from app.core.trl_calc import licence_year_of, month_end, rupees
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import (TrlDrive, TrlDriveLapsed, TrlEstablishment, TrlInspection, TrlLicenceYear, TrlSuspect,
                               TrlTradeCategory)
from app.schemas.trl import DriveAreaIn

from . import places
from .common import TrlContext, audit, get_setting, person_name, trl_context
from .field import inspector_for, inspectors
from .renewals import _late_now
from .unlicensed import OPEN, _month_label, current_drive

router = APIRouter()


async def owed_by_licence(db: AsyncSession, tenant_id: str) -> Dict[str, Decimal]:
    """What each licence not renewed owes today: this year's fee with the late fee, as the reports count it."""
    year = licence_year_of(today())
    pct = await _late_now(db, tenant_id, year, today())
    E, Y = TrlEstablishment, TrlLicenceYear
    rows = (await db.execute(select(E.id, Y.fee).join(Y, Y.establishment_id == E.id).where(
        E.tenant_id == tenant_id, E.status == "NOT_RENEWED", Y.year == year))).all()
    return {est_id: rupees(Decimal(str(fee or 0)) * (100 + pct) / 100) for est_id, fee in rows}


async def _lapsed(db: AsyncSession, tenant_id: str) -> List[TrlEstablishment]:
    return list((await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == tenant_id,
                                                                 TrlEstablishment.status == "NOT_RENEWED"))).scalars().all())


def _inside(spot: Optional[places.Spot], ward_id: str, ring: Optional[dict], ward_ids: set) -> bool:
    """In the drawn area by its position, or in a picked ward by the record's own ward, so ward totals match the reports."""
    if ring is None:
        return ward_id in ward_ids
    return spot is not None and geo.contains(ring, spot.lng, spot.lat)


async def _picked_lapsed(db: AsyncSession, drive: Optional[TrlDrive]) -> set:
    if drive is None:
        return set()
    return set((await db.execute(select(TrlDriveLapsed.establishment_id).where(TrlDriveLapsed.drive_id == drive.id))).scalars().all())


@router.post("/drives/from-map")
async def drive_from_map(payload: DriveAreaIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """What a drive over a drawn area or some wards would visit; with `dryRun` false, puts them into this month's drive."""
    ctx.require("unlicensed.manage")
    if bool(payload.ring) == bool(payload.ward_ids):
        raise bad_request("Draw an area, or pick wards.")
    ring = None
    if payload.ring:
        if any(len(c) != 2 or not (-180 <= c[0] <= 180 and -90 <= c[1] <= 90) for c in payload.ring):
            raise bad_request("The area drawn is not on the map. Draw it again.")
        ring = {"type": "Polygon", "coordinates": [payload.ring + [payload.ring[0]]]}
    ward_ids = set(payload.ward_ids)
    tid, now = ctx.tenant_id, today()
    month = f"{now:%Y-%m}"
    stmt = select(TrlDrive).where(TrlDrive.tenant_id == tid, TrlDrive.month == month)
    drive = await db.scalar(stmt if payload.dry_run else stmt.with_for_update())

    suspects = (await db.execute(select(TrlSuspect).where(TrlSuspect.tenant_id == tid, TrlSuspect.status.in_(OPEN)))).scalars().all()
    spots = await places.resolve(db, tid, "SUSPECT", [places.suspect_ref(s) for s in suspects])
    here = [s for s in suspects if _inside(spots.get(s.id), s.ward_id, ring, ward_ids)]
    # a place still to be visited, and not already in this drive
    new_places = [s for s in here if s.status == "NEW" and not (drive is not None and s.drive_id == drive.id)]

    ests = await _lapsed(db, tid)
    est_spots = await places.resolve(db, tid, "ESTABLISHMENT", [places.est_ref(e) for e in ests])
    inside = [e for e in ests if _inside(est_spots.get(e.id), e.ward_id, ring, ward_ids)]
    picked = await _picked_lapsed(db, drive)
    visiting = set((await db.execute(select(TrlInspection.establishment_id).where(
        TrlInspection.tenant_id == tid, TrlInspection.status == "DUE", TrlInspection.kind == "DRIVE_LAPSED"))).scalars().all())
    new_lapsed = [e for e in inside if e.id not in picked and e.id not in visiting]

    # the strongest cases and the highest unpaid fees first, up to the most one selection may add
    owed = await owed_by_licence(db, tid)
    likely_at = int((await get_setting(db, tid, "reports")).get("likelyAt") or 2)
    new_places.sort(key=lambda s: (-s.score, s.found_on, s.ref_no))
    new_lapsed.sort(key=lambda e: (-owed.get(e.id, Decimal(0)), e.licence_no))
    queue = ([("S", s) for s in new_places if s.score >= likely_at] + [("E", e) for e in new_lapsed]
             + [("S", s) for s in new_places if s.score < likely_at])
    limit = int((await get_setting(db, tid, "drive")).get("fromMapMax") or 60)
    chosen = queue[:limit]
    chosen_places = [x for k, x in chosen if k == "S"]
    chosen_lapsed = [x for k, x in chosen if k == "E"]

    team = await inspectors(db, tid)
    beats = await get_setting(db, tid, "inspection.beats") or {}
    who: Dict[str, str] = {}
    for _, x in chosen:
        who[x.id] = await inspector_for(db, tid, x.ward_id, team=team, beats=beats)
    by: Dict[str, int] = {}
    for u in who.values():
        by[u] = by.get(u, 0) + 1
    sent = drive is not None and drive.status == "SENT"
    out = {
        "places": len(chosen_places), "lapsed": len(chosen_lapsed), "foundPlaces": len(new_places), "foundLapsed": len(new_lapsed),
        "already": (len(here) - len(new_places)) + (len(inside) - len(new_lapsed)), "left": len(queue) - len(chosen), "max": limit,
        "approximate": sum(1 for k, x in chosen if ((spots if k == "S" else est_spots).get(x.id) or places.Spot(0, 0, "WARD_CENTRE")).approximate),
        "owed": float(sum(owed.get(e.id, Decimal(0)) for e in chosen_lapsed)),
        "month": month, "monthLabel": _month_label(month), "driveStatus": "SENT" if sent else "PLANNING",
        "dueOn": drive.due_on if drive else month_end(now),
        "byInspector": [{"name": n, "visits": by.get(u, 0)} for u, n in team], "added": False, "message": "",
    }
    if payload.dry_run:
        return out
    if not chosen:
        raise bad_request("There is nothing new to visit here.")
    if sent and not team:
        raise conflict("The city has no licensing inspectors to send the visits to.")
    if drive is None:
        drive = TrlDrive(tenant_id=tid, drive_no=f"DR-{month}", month=month, status="PLANNING", due_on=month_end(now), created_by=ctx.username)
        db.add(drive)
        await db.flush()
    for s in chosen_places:
        s.drive_id = drive.id
        if sent:
            s.status = "IN_DRIVE"
            db.add(TrlInspection(tenant_id=tid, kind="DRIVE_PLACE", suspect_id=s.id, drive_id=drive.id, ward_id=s.ward_id, risk="LOW",
                                 due_on=drive.due_on, inspector=who[s.id], status="DUE", created_by=ctx.username))
    risks = dict((await db.execute(select(TrlTradeCategory.id, TrlTradeCategory.risk).where(TrlTradeCategory.tenant_id == tid))).all())
    for e in chosen_lapsed:
        db.add(TrlDriveLapsed(tenant_id=tid, drive_id=drive.id, establishment_id=e.id, added_by=ctx.username))
        if sent:
            db.add(TrlInspection(tenant_id=tid, kind="DRIVE_LAPSED", establishment_id=e.id, drive_id=drive.id, ward_id=e.ward_id,
                                 risk=risks.get(e.category_id, "LOW"), due_on=drive.due_on, inspector=who[e.id], status="DUE",
                                 created_by=ctx.username))
    audit(db, ctx, "FROM_MAP", "drive", drive.id, None, {"places": len(chosen_places), "lapsed": len(chosen_lapsed), "sent": sent})
    await db.commit()
    n = len(chosen)
    visits = f"{n} {'visit' if n == 1 else 'visits'}"
    out["added"] = True
    out["message"] = (f"{visits} sent to the inspectors' phones for the {out['monthLabel']} drive." if sent
                      else f"{visits} added to the {out['monthLabel']} drive. Send the drive when it is ready.")
    return out


@router.get("/drives/current/lapsed")
async def list_drive_lapsed(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(5, ge=1, le=100),
                            ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The licences not renewed picked into this month's drive. Search a name or licence number."""
    ctx.require("unlicensed.view")
    drive = await current_drive(db, ctx.tenant_id)
    if drive is None:
        return page([], 0, skip, limit)
    E, L = TrlEstablishment, TrlDriveLapsed
    stmt = select(E).join(L, L.establishment_id == E.id).where(L.drive_id == drive.id, E.tenant_id == ctx.tenant_id, E.status == "NOT_RENEWED")
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(E.name.ilike(q) | E.licence_no.ilike(q))
    rows, total = await paginate(db, stmt.order_by(E.licence_no), skip, limit)
    return page([{"licenceNo": e.licence_no, "name": e.name} for (e,) in rows], total, skip, limit)


@router.delete("/drives/current/lapsed/{licence_no}")
async def drop_lapsed(licence_no: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Takes a licence not renewed out of this month's drive, until the drive is sent."""
    ctx.require("unlicensed.manage")
    drive = await current_drive(db, ctx.tenant_id)
    if drive is None or drive.status != "PLANNING":
        raise conflict("Only a drive still being planned can be changed.")
    row = await db.scalar(select(TrlDriveLapsed).join(TrlEstablishment, TrlEstablishment.id == TrlDriveLapsed.establishment_id)
                          .where(TrlDriveLapsed.drive_id == drive.id, TrlEstablishment.tenant_id == ctx.tenant_id,
                                 TrlEstablishment.licence_no == licence_no.strip().upper()))
    if row is not None:
        await db.delete(row)
        await db.commit()
    return {"message": f"{licence_no} is out of the drive."}


# ------------------------------------------------------------------------------------------------
# Near me
# ------------------------------------------------------------------------------------------------

@router.get("/map/near")
async def near(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180), search: Optional[str] = Query(None),
               skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), ctx: TrlContext = Depends(trl_context),
               db: AsyncSession = Depends(get_read_db)):
    """
    What is within the setting `map.nearMeM` of a point, nearest first: visits due now (drive visits, and routine ones due
    this week or overdue), licences not renewed and places that may be unlicensed. A record with a visit due is listed once, as the visit.
    """
    ctx.require("map.view")
    ctx.require("unlicensed.view")
    tid, now = ctx.tenant_id, today()
    radius = int((await get_setting(db, tid, "map")).get("nearMeM") or 500)
    E, S, I = TrlEstablishment, TrlSuspect, TrlInspection
    # drive visits, and routine ones due this week or overdue: a visit months away is not something to walk to now
    week_end = now + datetime.timedelta(days=int((await get_setting(db, tid, "inspection")).get("weekDays") or 7) - 1)
    visits = (await db.execute(select(I).where(I.tenant_id == tid, I.status == "DUE", (I.kind != "ROUTINE") | (I.due_on <= week_end))
                               .order_by(I.due_on))).scalars().all()
    due: Dict[Tuple[str, str], TrlInspection] = {}
    for v in visits:
        due.setdefault(("E", v.establishment_id) if v.establishment_id else ("S", v.suspect_id), v)

    ests = (await db.execute(select(E).where(E.tenant_id == tid, (E.status == "NOT_RENEWED")
                                             | E.id.in_([k for t, k in due if t == "E"] or [""])))).scalars().all()
    suspects = (await db.execute(select(S).where(S.tenant_id == tid, S.status.in_(OPEN)))).scalars().all()
    found: List[Tuple[str, object, places.Spot, int]] = []
    for kind, tag, rows, ref in (("ESTABLISHMENT", "E", ests, places.est_ref), ("SUSPECT", "S", suspects, places.suspect_ref)):
        spots = await places.resolve(db, tid, kind, [ref(r) for r in rows])
        for r in rows:
            sp = spots.get(r.id)
            if sp is None:
                continue
            d = geo.distance_m((lng, lat), (sp.lng, sp.lat))
            if d <= radius:
                found.append((tag, r, sp, int(round(d))))

    wards = {w.id: w for w in (await db.execute(select(Ward).where(Ward.tenant_id == tid))).scalars().all()}
    cats = dict((await db.execute(select(TrlTradeCategory.id, TrlTradeCategory.name).where(TrlTradeCategory.tenant_id == tid))).all())
    items = []
    for tag, r, sp, d in found:
        v = due.get((tag, r.id))
        w = wards.get(r.ward_id)
        item = {"type": "VISIT" if v else "LAPSED" if tag == "E" else "SUSPECT",
                "ref": r.licence_no if tag == "E" else r.ref_no,
                "name": r.name if tag == "E" else (r.sign_text or " ".join(x for x in (r.door_no, r.road_name) if x) or r.ref_no),
                "trade": cats.get(r.category_id) or "", "road": r.road_name, "licence": tag == "E",
                "notRenewed": tag == "E" and r.status == "NOT_RENEWED", "wardNumber": w.ward_number if w else None,
                "lat": sp.lat, "lng": sp.lng, "distanceM": d, "approximate": sp.approximate,
                "visitId": v.id if v else None, "dueOn": v.due_on if v else None, "mine": bool(v) and v.inspector == ctx.username,
                "overdue": bool(v) and v.due_on < now}
        items.append(item)
    if search and search.strip():
        q = search.strip().lower()
        items = [i for i in items if q in " ".join(str(i[k] or "") for k in ("name", "ref", "road", "trade")).lower()]
    items.sort(key=lambda i: (i["distanceM"], i["ref"]))
    return {**page(items[skip:skip + limit], len(items), skip, limit), "radiusM": radius}

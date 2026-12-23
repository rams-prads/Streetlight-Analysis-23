"""
Water quality (SRS WTR-FR-024): samples are taken at sampling points on the network and tested in a laboratory. A result outside a
limit fails the sample, which opens an area incident at once and tells everybody there not to drink the water. The incident can only
be closed after a fresh sample at the same point passes.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_read_db, get_write_db
from app.db.water_call_models import WaterIncident
from app.db.water_models import WaterComplaint, utcnow
from app.db.water_network_models import WaterAsset, WaterSample
from app.schemas.water_network import SampleIn, SampleResults
from .calls import call_types, load_complaint
from .common import (
    WaterAPIRoute, WaterContext, audit, bad_request, dumps, get_setting, loads, local_date, new_doc_no, not_found, notify, page, paginate, timeline, to_utc_naive, today, ward_maps,
    water_context,
)
from .incidents import _join, covering, open_incident
from .network import area_brief, areas_of, load_asset

router = APIRouter(route_class=WaterAPIRoute, prefix="/quality")


async def _tests(db: AsyncSession, tenant_id: str) -> Dict[str, Dict[str, Any]]:
    return {t["code"]: t for t in await get_setting(db, tenant_id, "quality.tests")}


def limit_text(t: Dict[str, Any]) -> str:
    low, high, unit = t.get("low"), t.get("high"), f" {t['unit']}" if t.get("unit") and t["unit"] != "count" else ""
    if low is not None and high is not None:
        return f"{low:g} to {high:g}{unit}"
    if high is not None:
        return "none" if high == 0 else f"up to {high:g}{unit}"
    return f"at least {low:g}{unit}" if low is not None else "no limit"


def sample_dict(s: WaterSample, p: WaterAsset, areas: Dict, wards: Dict, retest_no: Optional[str] = None) -> Dict[str, Any]:
    ward, results = wards.get(p.ward_id or "", {}), loads(s.results_json, [])
    return {"sampleNo": s.sample_no, "pointNo": p.asset_no, "pointName": p.name, "latitude": p.latitude, "longitude": p.longitude, "wardNumber": ward.get("wardNumber"),
            "wardName": ward.get("wardName"), "dma": area_brief(areas.get(p.dma_id or "")), "reason": s.reason, "complaintNo": s.complaint_no, "retestOf": retest_no,
            "takenAt": s.taken_at, "takenBy": s.taken_by, "note": s.note, "status": s.status, "lab": s.lab, "results": results, "failed": [r["name"] for r in results if not r["ok"]],
            "reportRef": s.report_ref, "resultBy": s.result_by, "resultAt": s.result_at, "incidentNo": s.incident_no}


async def _sample_dicts(db: AsyncSession, tenant_id: str, rows: List[Any]) -> List[Dict[str, Any]]:
    areas, (wards, _) = await areas_of(db, tenant_id, active=False), await ward_maps(db, tenant_id)
    before = dict((await db.execute(select(WaterSample.id, WaterSample.sample_no).where(WaterSample.id.in_([s.retest_of_id for s, _ in rows if s.retest_of_id] or ["__none__"])))).all())
    return [sample_dict(s, p, areas, wards, before.get(s.retest_of_id or "")) for s, p in rows]


async def _latest(db: AsyncSession, tenant_id: str, point_ids: List[str], done: bool = False) -> Dict[str, WaterSample]:
    """point -> its latest sample; the latest with a result when `done`."""
    out: Dict[str, WaterSample] = {}
    stmt = select(WaterSample).where(WaterSample.tenant_id == tenant_id, WaterSample.point_id.in_(point_ids or ["__none__"]))
    if done:
        stmt = stmt.where(WaterSample.status != "AT_LAB")
    for s in (await db.execute(stmt.order_by(WaterSample.taken_at, WaterSample.created_at))).scalars().all():
        out[s.point_id] = s
    return out


async def unsafe_points(db: AsyncSession, i: WaterIncident) -> List[str]:
    """The points whose failed sample is behind an incident and that have not passed since."""
    ids = set((await db.execute(select(WaterSample.point_id).where(WaterSample.tenant_id == i.tenant_id, WaterSample.incident_no == i.incident_no, WaterSample.status == "FAILED"))).scalars().all())
    bad = [p for p, s in (await _latest(db, i.tenant_id, list(ids), done=True)).items() if s.status != "PASSED"]
    return list((await db.execute(select(WaterAsset.name).where(WaterAsset.id.in_(bad or ["__none__"])).order_by(WaterAsset.name))).scalars().all())


async def last_test(db: AsyncSession, tenant_id: str, area_ids: List[str]) -> Optional[Dict[str, Any]]:
    """The newest result of a consumer's DMA, else of their pressure zone."""
    for column, area_id in zip((WaterAsset.dma_id, WaterAsset.zone_id), area_ids if len(area_ids) == 2 else [*area_ids, None]):
        s = await db.scalar(select(WaterSample).join(WaterAsset, WaterAsset.id == WaterSample.point_id).where(WaterSample.tenant_id == tenant_id, WaterSample.status != "AT_LAB",
                                                                                                             column == (area_id or "__none__")).order_by(WaterSample.taken_at.desc()).limit(1))
        if s:
            return {"takenAt": s.taken_at, "passed": s.status == "PASSED", "sampleNo": s.sample_no}
    return None


@router.get("/tests")
async def list_tests(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("quality.view")
    return [{**t, "limitText": limit_text(t)} for t in (await _tests(db, ctx.tenant_id)).values()]


@router.get("/points")
async def list_points(due: bool = Query(False), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                      ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """The sampling points: what the last sample said and when the next is due, the most pressing first."""
    ctx.require("quality.view")
    X = WaterAsset
    stmt = select(X).where(X.tenant_id == ctx.tenant_id, X.kind == "SAMPLING_POINT", X.status != "RETIRED", ctx.ward_filter(X.ward_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(X.asset_no.ilike(like), X.name.ilike(like)))
    points = (await db.execute(stmt.order_by(X.asset_no))).scalars().all()
    latest, areas, (wards, _) = await _latest(db, ctx.tenant_id, [p.id for p in points]), await areas_of(db, ctx.tenant_id, active=False), await ward_maps(db, ctx.tenant_id)
    usual, now = int((await get_setting(db, ctx.tenant_id, "quality.onFail")).get("everyDays", 30)), today()
    items = []
    for p in points:
        s, every, ward = latest.get(p.id), p.sample_every_days or usual, wards.get(p.ward_id or "", {})
        # never sampled, or failed and not sampled again: due today
        next_on = now if s is None or s.status == "FAILED" else local_date(s.taken_at) + datetime.timedelta(days=every)
        items.append({"pointNo": p.asset_no, "name": p.name, "latitude": p.latitude, "longitude": p.longitude, "wardNumber": ward.get("wardNumber"), "wardName": ward.get("wardName"),
                      "dma": area_brief(areas.get(p.dma_id or "")), "everyDays": every, "nextOn": next_on, "due": next_on <= now and not (s and s.status == "AT_LAB"),
                      "last": {"sampleNo": s.sample_no, "takenAt": s.taken_at, "status": s.status, "incidentNo": s.incident_no} if s else None})
    count = sum(1 for i in items if i["due"])
    rank = {"FAILED": 0, "AT_LAB": 2}
    items = sorted((i for i in items if i["due"] or not due), key=lambda i: (rank.get(i["last"]["status"], 3) if i["last"] else 1, i["nextOn"], i["pointNo"]))
    return {**page(items[skip:skip + limit], len(items), skip, limit), "dueCount": count}


@router.get("/samples")
async def list_samples(status: Optional[str] = Query(None), point_no: Optional[str] = Query(None, alias="pointNo"), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                       limit: int = Query(50, ge=1, le=100), ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("quality.view")
    stmt = select(WaterSample, WaterAsset).join(WaterAsset, WaterAsset.id == WaterSample.point_id).where(WaterSample.tenant_id == ctx.tenant_id, ctx.ward_filter(WaterAsset.ward_id))
    if status:
        stmt = stmt.where(WaterSample.status == status.upper())
    if point_no:
        stmt = stmt.where(WaterAsset.asset_no == point_no.strip().upper())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(WaterSample.sample_no.ilike(like), WaterAsset.name.ilike(like), WaterAsset.asset_no.ilike(like), WaterSample.incident_no.ilike(like), WaterSample.complaint_no.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(WaterSample.taken_at.desc(), WaterSample.created_at.desc()), skip, limit)
    return page(await _sample_dicts(db, ctx.tenant_id, list(rows)), total, skip, limit)


async def _load(db: AsyncSession, ctx: WaterContext, sample_no: str) -> WaterSample:
    s = await db.scalar(select(WaterSample).where(WaterSample.tenant_id == ctx.tenant_id, WaterSample.sample_no == sample_no.strip().upper()).with_for_update())
    if s is None:
        raise not_found(f"Sample {sample_no} not found.")
    return s


@router.post("/samples", status_code=201)
async def take_sample(payload: SampleIn, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("quality.sample")
    p = await load_asset(db, ctx, payload.point_no, "SAMPLING_POINT")
    if p.status != "WORKING":
        raise bad_request(f"{p.asset_no} is out of use.")
    if p.ward_id:
        ctx.ensure_scope(p.ward_id)
    now = utcnow()
    taken = to_utc_naive(payload.taken_at) if payload.taken_at else now
    if taken > now + datetime.timedelta(minutes=5) or taken < now - datetime.timedelta(days=7):
        raise bad_request("Give the time it was taken: within the last 7 days, not in the future.")
    c: Optional[WaterComplaint] = await load_complaint(db, ctx, payload.complaint_no) if payload.reason == "COMPLAINT" and payload.complaint_no else None
    if payload.reason == "COMPLAINT" and c is None:
        raise bad_request("Give the complaint the sample is for.")
    before = await _load(db, ctx, payload.retest_of) if payload.retest_of else None
    if payload.reason == "RETEST" and (before is None or before.point_id != p.id or before.status != "FAILED"):
        raise bad_request("Choose the failed sample of this point that is tested again.")
    s = WaterSample(tenant_id=ctx.tenant_id, sample_no=await new_doc_no(db, ctx.tenant_id, "WQS", "sample"), point_id=p.id, reason=payload.reason, complaint_no=c.complaint_no if c else None,
                    retest_of_id=before.id if before else None, taken_at=taken, taken_by=ctx.username, note=(payload.note or "").strip() or None, status="AT_LAB", created_at=now)
    db.add(s)
    await db.flush()
    if c:
        timeline(db, ctx, "complaint", c.id, "SAMPLE", f"Water sample {s.sample_no} taken at {p.name}")
    audit(db, ctx, "SAMPLE_TAKEN", "sample", s.id, None, {"sampleNo": s.sample_no, "point": p.asset_no})
    await db.commit()
    return (await _sample_dicts(db, ctx.tenant_id, [(s, p)]))[0]


@router.post("/samples/{sample_no}/results")
async def enter_results(sample_no: str, payload: SampleResults, ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """The laboratory's results, set against the limits in force. Outside a limit: the area is warned at once."""
    ctx.require("quality.result")
    s = await _load(db, ctx, sample_no)
    if s.status != "AT_LAB":
        raise bad_request(f"{s.sample_no} already has its results. Take a fresh sample to test again.")
    p, tests = await db.get(WaterAsset, s.point_id), await _tests(db, ctx.tenant_id)
    given = {r.code.upper(): r.value for r in payload.results}
    if set(given) - set(tests):
        raise bad_request("Choose the tests from the list.")
    missing = [t["en"] for c, t in tests.items() if t.get("required") and c not in given]
    if missing:
        raise bad_request(f"Enter the result of {', '.join(missing)}.")
    rows = []
    for code, t in tests.items():
        if code in given:
            v, low, high = given[code], t.get("low"), t.get("high")
            ok = (low is None or v >= Decimal(str(low))) and (high is None or v <= Decimal(str(high)))
            rows.append({"code": code, "name": t["en"], "nameTe": t.get("te"), "value": float(v), "unit": t.get("unit"), "low": low, "high": high, "limitText": limit_text(t), "ok": ok})
    bad = [r for r in rows if not r["ok"]]
    s.results_json, s.lab, s.report_ref, s.result_by, s.result_at, s.status = dumps(rows), payload.lab.strip(), payload.report_ref, ctx.username, utcnow(), "FAILED" if bad else "PASSED"
    told, message = 0, f"{s.sample_no} passed"
    if bad:
        incident, told = await _warn(db, ctx, s, p, bad, tests)
        message = f"{s.sample_no} failed. {incident.incident_no} is open" + (f" and {told} people are told" if told else "; the area was already warned")
    c = await db.scalar(select(WaterComplaint).where(WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.complaint_no == s.complaint_no)) if s.complaint_no else None
    if c:
        timeline(db, ctx, "complaint", c.id, "SAMPLE", f"Water sample {s.sample_no} {'failed: ' + ', '.join(r['name'] for r in bad) if bad else 'passed'}")
    audit(db, ctx, f"SAMPLE_{s.status}", "sample", s.id, None, {"sampleNo": s.sample_no, "failed": [r["code"] for r in bad], "incidentNo": s.incident_no, "told": told})
    await db.commit()
    return {**(await _sample_dicts(db, ctx.tenant_id, [(s, p)]))[0], "message": message, "told": told}


def _advice(tests: Dict[str, Dict[str, Any]], bad: List[Dict[str, Any]]) -> str:
    """Boiling is advised only where it helps: germs, or too little chlorine to kill them."""
    helps = all(tests[r["code"]].get("boil") and (r["low"] is None or r["value"] < r["low"]) for r in bad)
    return "Use other water for drinking and cooking until we tell you it is safe." + (" If you have none, boil it well first." if helps else "")


async def _warn(db: AsyncSession, ctx: WaterContext, s: WaterSample, p: WaterAsset, bad: List[Dict[str, Any]], tests: Dict[str, Dict[str, Any]]):
    """A failed sample's incident: the one already open there, or a new one for the point's DMA (its zone or ward where it has none)."""
    rule, kinds = await get_setting(db, ctx.tenant_id, "quality.onFail"), await call_types(db, ctx.tenant_id)
    kind = kinds.get(rule.get("callCode", "CONTAMINATED"))
    if kind is None:
        raise bad_request("The call-for-service list has no line for unsafe water. Add it there first.")
    what = ", ".join(f"{r['name']} {r['value']:g} (limit {r['limitText']})" for r in bad)
    c = await db.scalar(select(WaterComplaint).where(WaterComplaint.tenant_id == ctx.tenant_id, WaterComplaint.complaint_no == s.complaint_no)) if s.complaint_no else None
    known, told = await covering(db, ctx.tenant_id, p.ward_id, kind.code, lng=p.longitude, lat=p.latitude), 0
    if known:
        incident = known[0]
        if c and c.status != "CLOSED":
            from .calls import call_of
            call = await call_of(db, c)
            if call.incident_id is None:
                await _join(db, ctx, incident, c, call)
    else:
        areas = await areas_of(db, ctx.tenant_id)
        area = areas.get(p.dma_id or "") or areas.get(p.zone_id or "")
        if area is None and not p.ward_id:
            raise bad_request(f"Put {p.asset_no} in a DMA or ward first, so the right people are told.")
        incident, told, _ = await open_incident(db, ctx, kind=kind, title=f"Water not safe to drink near {p.name}", areas=[area] if area else [], wards=[p.ward_id] if p.ward_id else [],
                                                eta=utcnow() + datetime.timedelta(hours=float(rule.get("fixHours", 24))), started=s.taken_at, lat=p.latitude, lng=p.longitude,
                                                note=_advice(tests, bad), complaint_nos=[s.complaint_no] if c and c.status != "CLOSED" else [])
    s.incident_no = incident.incident_no
    for who in dict.fromkeys((await get_setting(db, ctx.tenant_id, "complaint.escalation"))[:2]):
        await notify(db, ctx.tenant_id, recipient=who, channel="IN_APP", template="SAMPLE_FAILED", ref_no=s.sample_no,
                     message_en=f"Water sample {s.sample_no} at {p.name} failed: {what}. Incident {incident.incident_no}.", message_te=f"నీటి నమూనా {s.sample_no} ({p.name}) విఫలమైంది. {incident.incident_no}.")
    return incident, told

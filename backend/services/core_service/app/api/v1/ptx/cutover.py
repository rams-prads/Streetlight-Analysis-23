"""
Before this system takes over from the old one or the state platform: ward totals from the source against what was loaded here, signed
off by an officer who did not prepare them (SRS PTX-FR-003).
"""
from decimal import Decimal
from typing import Dict

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ptx_calc import money
from app.db.ptx_models import PtxAssessment, PtxLedger, PtxProperty, utcnow
from app.db.ptx_rule_models import PtxCutoverCheck, PtxLegacyYear
from app.db.session import get_read_db, get_write_db
from app.schemas.ptx_rules import CutoverIn, CutoverSign
from .common import PtxAPIRoute, PtxContext, audit, bad_request, dumps, loads, new_doc_no, not_found, page, paginate, ptx_context, ward_maps

router = APIRouter(route_class=PtxAPIRoute)
FIELDS = ("assessments", "annualDemand", "arrears", "collection")


async def _loaded(db: AsyncSession, tenant_id: str) -> Dict[str, Dict]:
    """What is in this system for each ward: records with a final assessment, their yearly tax, arrears brought in and earlier collections."""
    out: Dict[str, Dict] = {}

    def put(rows, *names):
        for ward_id, *values in rows:
            out.setdefault(ward_id, {}).update(dict(zip(names, values)))

    put((await db.execute(select(PtxProperty.ward_id, func.count(func.distinct(PtxProperty.id)), func.coalesce(func.sum(PtxAssessment.annual_tax), 0)).join(
        PtxAssessment, PtxAssessment.property_id == PtxProperty.id).where(PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE",
                                                                         PtxAssessment.status == "FINAL").group_by(PtxProperty.ward_id))).all(), "assessments", "annualDemand")
    put((await db.execute(select(PtxLedger.ward_id, func.sum(PtxLedger.amount)).where(PtxLedger.tenant_id == tenant_id, PtxLedger.txn_type == "OPENING_ARREAR")
                          .group_by(PtxLedger.ward_id))).all(), "arrears")
    put((await db.execute(select(PtxProperty.ward_id, func.sum(PtxLegacyYear.collection)).join(PtxProperty, PtxProperty.id == PtxLegacyYear.property_id)
                          .where(PtxLegacyYear.tenant_id == tenant_id).group_by(PtxProperty.ward_id))).all(), "collection")
    return out


def check_dict(c: PtxCutoverCheck, full: bool = False) -> Dict:
    rows = loads(c.rows_json, [])
    out = {"checkNo": c.check_no, "source": c.source, "asOf": c.as_of, "wards": len(rows), "differences": c.differences, "status": c.status,
           "createdBy": c.created_by, "createdAt": c.created_at, "signedBy": c.signed_by, "signedAt": c.signed_at, "signNote": c.sign_note}
    if full:
        out["rows"] = rows
        out["totals"] = {side: {f: round(sum(r[side][f] for r in rows), 2) for f in FIELDS} for side in ("source", "loaded")}
    return out


@router.get("/migration/cutover-checks")
async def list_checks(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), search: str = Query(""), ctx: PtxContext = Depends(ptx_context),
                      db: AsyncSession = Depends(get_read_db)):
    ctx.require_any(["migration.run", "cutover.sign"])
    stmt = select(PtxCutoverCheck).where(PtxCutoverCheck.tenant_id == ctx.tenant_id)
    if search.strip():
        stmt = stmt.where(PtxCutoverCheck.check_no.ilike(f"%{search.strip()}%") | PtxCutoverCheck.source.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(PtxCutoverCheck.created_at.desc()), skip, limit)
    return page([check_dict(c) for (c,) in rows], total, skip, limit)


async def _load(db: AsyncSession, ctx: PtxContext, number: str) -> PtxCutoverCheck:
    c = await db.scalar(select(PtxCutoverCheck).where(PtxCutoverCheck.tenant_id == ctx.tenant_id, PtxCutoverCheck.check_no == number))
    if c is None:
        raise not_found(f"Check {number} not found.")
    return c


@router.get("/migration/cutover-checks/{number}")
async def get_check(number: str, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require_any(["migration.run", "cutover.sign"])
    c = await _load(db, ctx, number)
    return {**check_dict(c, full=True), "canSign": c.status == "OPEN" and ctx.can("cutover.sign") and c.created_by != ctx.username}


@router.post("/migration/cutover-checks", status_code=201)
async def run_check(payload: CutoverIn, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("migration.run")
    wards, _ = await ward_maps(db, ctx.tenant_id)
    by_number = {w["wardNumber"]: w for w in wards.values()}
    unknown = sorted({r.ward_number for r in payload.rows} - set(by_number))
    if unknown:
        raise bad_request(f"There is no ward {', '.join(map(str, unknown))} here.")
    if len({r.ward_number for r in payload.rows}) != len(payload.rows):
        raise bad_request("Each ward may appear only once.")
    loaded, rows, differences = await _loaded(db, ctx.tenant_id), [], 0
    given = {r.ward_number: r for r in payload.rows}
    numbers = sorted(set(given) | {wards[w]["wardNumber"] for w in loaded if w in wards})
    for number in numbers:
        r, have = given.get(number), loaded.get(by_number[number]["wardId"], {})
        source = {"assessments": r.assessments if r else 0, "annualDemand": float(money(r.annual_demand)) if r else 0.0,
                  "arrears": float(money(r.arrears)) if r else 0.0, "collection": float(money(r.collection)) if r else 0.0}
        here = {"assessments": int(have.get("assessments") or 0), **{f: float(money(have.get(f) or 0)) for f in FIELDS[1:]}}
        off = [f for f in FIELDS if abs(Decimal(str(here[f])) - Decimal(str(source[f]))) >= 1]
        differences += bool(off)
        rows.append({"wardNumber": number, "wardName": by_number[number]["wardName"], "source": source, "loaded": here, "differs": off})
    c = PtxCutoverCheck(tenant_id=ctx.tenant_id, check_no=await new_doc_no(db, ctx.tenant_id, "PCO", "cutover"), source=payload.source.strip(), as_of=payload.as_of,
                        rows_json=dumps(rows), differences=differences, created_by=ctx.username)
    db.add(c)
    audit(db, ctx, "CUTOVER_CHECK", "cutover", c.id, None, {"checkNo": c.check_no, "wards": len(rows), "differences": differences})
    await db.commit()
    return {**check_dict(c, full=True), "canSign": False}


@router.post("/migration/cutover-checks/{number}/sign")
async def sign_check(number: str, payload: CutoverSign, ctx: PtxContext = Depends(ptx_context), db: AsyncSession = Depends(get_write_db)):
    """Accepts the totals. Where wards differ, the note says why that is acceptable."""
    ctx.require("cutover.sign")
    c = await _load(db, ctx, number)
    if c.status != "OPEN":
        raise bad_request("This check is already signed off.")
    if c.created_by == ctx.username:
        raise bad_request("You prepared this check, so someone else must sign it off.")
    if c.differences and len(payload.note.strip()) < 20:
        raise bad_request(f"{c.differences} ward{'s differ' if c.differences > 1 else ' differs'}. Explain the difference before signing off.")
    c.status, c.signed_by, c.signed_at, c.sign_note = "SIGNED_OFF", ctx.username, utcnow(), payload.note.strip()
    audit(db, ctx, "CUTOVER_SIGNED", "cutover", c.id, {"status": "OPEN"}, {"checkNo": c.check_no, "differences": c.differences, "note": c.sign_note})
    await db.commit()
    return {**check_dict(c, full=True), "canSign": False}

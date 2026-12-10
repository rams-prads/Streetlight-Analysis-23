"""
Publication of accounts and Finance Commission conditions (FIN-F27). Provisional accounts of an ended year, and audited
accounts of a closed one, are prepared with the statements as they stand, published by a second person and then open to anyone
without signing in. Years before the books began here are recorded with where they are published. The national platform is not
connected: the figures download as a file and the acknowledgement is entered. The checklist says, for a grant year, which
conditions the register itself shows to be met and which are confirmed by hand with their evidence.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, forbidden, loads, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import FinFcCheck, FinPublication, FinVoucher, FinYear, FinYearClose
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import ExternalPublicationIn, FcCheckIn, FcGrowthIn, NationalIn, PublicationIn, ReasonBody
from .common import FinContext, audit, csv_response, fin_context, get_setting, set_setting
from .sources import MODULES
from .statements import BUILDERS, build

router = APIRouter()
public = APIRouter()
KINDS = {"PROVISIONAL": "Provisional accounts", "AUDITED": "Audited accounts"}
OPINIONS = {"UNQUALIFIED": "Unqualified opinion", "QUALIFIED": "Qualified opinion", "ADVERSE": "Adverse opinion",
            "DISCLAIMER": "Disclaimer of opinion"}


def year_code(start: int) -> str:
    return f"{start}-{(start + 1) % 100:02d}"


def code_back(code: str, years: int) -> str:
    return year_code(int(code[:4]) - years)


def current_code() -> str:
    now = today()
    return year_code(now.year if now.month >= 4 else now.year - 1)


async def _closed(db: AsyncSession, year_id: Optional[str]) -> bool:
    return bool(year_id and await db.scalar(select(FinYearClose.id).where(FinYearClose.year_id == year_id,
                                                                          FinYearClose.status == "CLOSED").limit(1)))


async def _row(db: AsyncSession, p: FinPublication) -> Dict:
    stale = p.status != "WITHDRAWN" and p.kind == "AUDITED" and p.year_id is not None and not await _closed(db, p.year_id)
    return {"id": p.id, "yearCode": p.year_code, "kind": p.kind, "kindName": KINDS[p.kind], "status": p.status,
            "elsewhere": p.snapshot_json is None, "externalUrl": p.external_url, "auditor": p.auditor, "opinion": p.opinion,
            "opinionName": OPINIONS.get(p.opinion or ""), "auditedOn": p.audited_on, "publishedOn": p.published_on,
            "nationalRef": p.national_ref, "nationalOn": p.national_on, "preparedBy": p.prepared_by, "publishedBy": p.published_by,
            "warning": "The year was reopened after these accounts were prepared." if stale else None}


async def _publication(db: AsyncSession, ctx: FinContext, publication_id: str, lock: bool = False) -> FinPublication:
    stmt = select(FinPublication).where(FinPublication.tenant_id == ctx.tenant_id, FinPublication.id == publication_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This publication was not found.")
    return row


async def publication_detail(db: AsyncSession, ctx: FinContext, p: FinPublication) -> Dict:
    statements = loads(p.snapshot_json, []) if p.snapshot_json else []
    return {**await _row(db, p), "withdrawReason": p.withdraw_reason,
            "statements": [{"title": s["title"], "columns": s["columns"], "totals": [x["total"] for x in s["sections"]] + s["totals"]}
                           for s in statements],
            "can": {"publish": p.status == "PREPARED" and ctx.can("publication.publish") and p.prepared_by != ctx.username,
                    "withdraw": p.status != "WITHDRAWN" and ctx.can("publication.publish"),
                    "national": p.status == "PUBLISHED" and ctx.can("publication.prepare")}}


@router.get("/publications")
async def list_publications(search: Optional[str] = Query(None), kind: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                            limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context),
                            db: AsyncSession = Depends(get_read_db)):
    ctx.require("publication.view")
    stmt = select(FinPublication).where(FinPublication.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinPublication.year_code.ilike(like), FinPublication.auditor.ilike(like), FinPublication.national_ref.ilike(like)))
    if kind:
        stmt = stmt.where(FinPublication.kind == kind)
    rows, total = await paginate(db, stmt.order_by(FinPublication.year_code.desc(), FinPublication.created_at.desc()), skip, limit)
    return page([await _row(db, p) for p, in rows], total, skip, limit)


async def _free_to_add(db: AsyncSession, ctx: FinContext, code: str, kind: str) -> None:
    if await db.scalar(select(FinPublication.id).where(FinPublication.tenant_id == ctx.tenant_id, FinPublication.year_code == code,
                                                       FinPublication.kind == kind, FinPublication.status != "WITHDRAWN")):
        raise conflict(f"{KINDS[kind]} of {code} are already recorded. Withdraw them first.")


def _audit_facts(p, end: Optional[datetime.date]) -> None:
    if p.kind != "AUDITED":
        return
    if not (p.auditor and p.opinion and p.audited_on):
        raise bad_request("Audited accounts need the auditor, their opinion and the date of the audit report.")
    if p.audited_on > today() or (end and p.audited_on <= end):
        raise bad_request("The audit report is dated after the year ends, up to today.")


async def prepare(db: AsyncSession, ctx: FinContext, p: PublicationIn) -> FinPublication:
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.id == p.year_id))
    if year is None:
        raise bad_request("Choose a financial year.")
    if year.end_date >= today():
        raise bad_request(f"{year.code} has not ended. Accounts are published after the year.")
    if p.kind == "AUDITED" and not await _closed(db, year.id):
        raise bad_request(f"Close {year.code} before publishing its audited accounts.")
    _audit_facts(p, year.end_date)
    await _free_to_add(db, ctx, year.code, p.kind)
    statements = [await build(db, ctx, kind, year.id, None) for kind in BUILDERS]
    row = FinPublication(tenant_id=ctx.tenant_id, year_code=year.code, year_id=year.id, kind=p.kind, snapshot_json=dumps(statements),
                         auditor=p.auditor if p.kind == "AUDITED" else None, opinion=p.opinion if p.kind == "AUDITED" else None,
                         audited_on=p.audited_on if p.kind == "AUDITED" else None, prepared_by=ctx.username)
    db.add(row)
    await db.flush()
    audit(db, ctx, "ACCOUNTS_PREPARED", "publication", row.id, None, {"year": year.code, "kind": p.kind})
    return row


@router.post("/publications", status_code=201)
async def add_publication(payload: PublicationIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.prepare")
    row = await prepare(db, ctx, payload)
    await db.commit()
    return await publication_detail(db, ctx, row)


async def record_elsewhere(db: AsyncSession, ctx: FinContext, p: ExternalPublicationIn) -> FinPublication:
    if p.year_code >= current_code():
        raise bad_request("Only years that have ended can be recorded.")
    held = await db.scalar(select(FinYear.id).join(FinVoucher, (FinVoucher.tenant_id == FinYear.tenant_id)
                                                   & (FinVoucher.voucher_date >= FinYear.start_date)
                                                   & (FinVoucher.voucher_date <= FinYear.end_date))
                           .where(FinYear.tenant_id == ctx.tenant_id, FinYear.code == p.year_code, FinVoucher.status == "POSTED").limit(1))
    if held:
        raise bad_request(f"The books of {p.year_code} are here: prepare the accounts from them.")
    _audit_facts(p, datetime.date(int(p.year_code[:4]) + 1, 3, 31))
    if p.published_on > today():
        raise bad_request("They cannot have been published in the future.")
    await _free_to_add(db, ctx, p.year_code, p.kind)
    row = FinPublication(tenant_id=ctx.tenant_id, prepared_by=ctx.username, **p.model_dump())
    db.add(row)
    await db.flush()
    audit(db, ctx, "ACCOUNTS_RECORDED", "publication", row.id, None, {"year": p.year_code, "kind": p.kind})
    return row


@router.post("/publications/elsewhere", status_code=201)
async def add_external(payload: ExternalPublicationIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.prepare")
    row = await record_elsewhere(db, ctx, payload)
    await db.commit()
    return await publication_detail(db, ctx, row)


@router.get("/publications/{publication_id}")
async def get_publication(publication_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("publication.view")
    return await publication_detail(db, ctx, await _publication(db, ctx, publication_id))


async def publish(db: AsyncSession, ctx: FinContext, p: FinPublication) -> None:
    if p.status != "PREPARED":
        raise conflict("These accounts are not waiting to be published.")
    if p.prepared_by == ctx.username:
        raise forbidden("Someone other than the preparer publishes accounts.")
    if p.kind == "AUDITED" and p.year_id and not await _closed(db, p.year_id):
        raise conflict("The year was reopened. Close it and prepare the accounts again.")
    p.status, p.published_by = "PUBLISHED", ctx.username
    p.published_on = p.published_on or today()
    audit(db, ctx, "ACCOUNTS_PUBLISHED", "publication", p.id, None, {"year": p.year_code, "kind": p.kind})
    await db.flush()


@router.post("/publications/{publication_id}/publish")
async def publish_publication(publication_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.publish")
    row = await _publication(db, ctx, publication_id, lock=True)
    await publish(db, ctx, row)
    await db.commit()
    return await publication_detail(db, ctx, row)


@router.post("/publications/{publication_id}/withdraw")
async def withdraw(publication_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.publish")
    row = await _publication(db, ctx, publication_id, lock=True)
    if row.status == "WITHDRAWN":
        raise conflict("These accounts are already withdrawn.")
    row.status, row.withdraw_reason = "WITHDRAWN", payload.reason
    audit(db, ctx, "ACCOUNTS_WITHDRAWN", "publication", row.id, None, {"reason": payload.reason})
    await db.commit()
    return await publication_detail(db, ctx, row)


@router.post("/publications/{publication_id}/national")
async def national(publication_id: str, payload: NationalIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.prepare")
    row = await _publication(db, ctx, publication_id, lock=True)
    if row.status != "PUBLISHED":
        raise conflict("Publish the accounts first.")
    if payload.submitted_on > today():
        raise bad_request("They cannot have been submitted in the future.")
    row.national_ref, row.national_on = payload.reference, payload.submitted_on
    audit(db, ctx, "ACCOUNTS_NATIONAL", "publication", row.id, None, {"reference": payload.reference})
    await db.commit()
    return await publication_detail(db, ctx, row)


def _file(p: FinPublication):
    body: List[List] = []
    statements = loads(p.snapshot_json, [])
    for s in statements:
        body += [["", "", "", ""], ["", s["title"].upper(), s["columns"][0], s["columns"][1]]]
        for section in s["sections"]:
            body.append(["", section["label"], "", ""])
            for row in section["rows"]:
                body.append([row["code"], row["name"], f"{row['current']:.2f}", f"{row['previous']:.2f}"])
                body += [[a["code"], "    " + a["name"], f"{a['current']:.2f}", f"{a['previous']:.2f}"] for a in row["accounts"]]
            total = section["total"]
            body.append(["", total["label"], f"{total['current']:.2f}", f"{total['previous']:.2f}"])
        body += [["", t["label"], f"{t['current']:.2f}", f"{t['previous']:.2f}"] for t in s["totals"]]
    notes = [f"{KINDS[p.kind]} {p.year_code}"]
    if statements and statements[0].get("sample"):
        notes.insert(0, "SAMPLE CHART - not the city's official chart of accounts")
    if p.kind == "AUDITED":
        notes.append(f"Audited by {p.auditor}: {OPINIONS[p.opinion]}, {p.audited_on}")
    return csv_response(f"{p.kind.lower()}-accounts-{p.year_code}.csv", ["code", "particulars", "current", "previous"], body, notes)


@router.get("/publications/{publication_id}/export")
async def export_publication(publication_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("publication.view")
    row = await _publication(db, ctx, publication_id)
    if not row.snapshot_json:
        raise bad_request("These accounts were published elsewhere; there is no file here.")
    return _file(row)


# ------------------------------------------------------------------------------------------------
# The public pages: published accounts only, no sign-in, no personal data
# ------------------------------------------------------------------------------------------------

def _open(p: FinPublication) -> Dict:
    return {"id": p.id, "yearCode": p.year_code, "kind": p.kind, "kindName": KINDS[p.kind], "publishedOn": p.published_on,
            "auditor": p.auditor, "opinionName": OPINIONS.get(p.opinion or ""), "auditedOn": p.audited_on,
            "externalUrl": p.external_url, "elsewhere": p.snapshot_json is None}


def _published(tenant: str):
    return select(FinPublication).where(FinPublication.tenant_id == tenant.strip().upper(), FinPublication.status == "PUBLISHED")


@public.get("/public/accounts")
async def public_accounts(tenant: str = Query(..., max_length=50), search: Optional[str] = Query(None, max_length=40),
                          skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), db: AsyncSession = Depends(get_read_db)):
    stmt = _published(tenant)
    if search and search.strip():
        stmt = stmt.where(FinPublication.year_code.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(FinPublication.year_code.desc(), FinPublication.kind), skip, limit)
    return page([_open(p) for p, in rows], total, skip, limit)


async def _public_one(db: AsyncSession, tenant: str, publication_id: str) -> FinPublication:
    row = await db.scalar(_published(tenant).where(FinPublication.id == publication_id))
    if row is None:
        raise not_found("These accounts are not published.")
    return row


@public.get("/public/accounts/{publication_id}")
async def public_account(publication_id: str, tenant: str = Query(..., max_length=50), db: AsyncSession = Depends(get_read_db)):
    row = await _public_one(db, tenant, publication_id)
    statements = loads(row.snapshot_json, []) if row.snapshot_json else []
    keep = ("title", "columns", "sections", "totals", "from", "to", "sample", "notes")
    return {**_open(row), "statements": [{k: s.get(k) for k in keep} for s in statements]}


@public.get("/public/accounts/{publication_id}/export")
async def public_export(publication_id: str, tenant: str = Query(..., max_length=50), db: AsyncSession = Depends(get_read_db)):
    row = await _public_one(db, tenant, publication_id)
    if not row.snapshot_json:
        raise not_found("These accounts are published elsewhere.")
    return _file(row)


# ------------------------------------------------------------------------------------------------
# Finance Commission conditions for a grant year
# ------------------------------------------------------------------------------------------------

async def _collected(db: AsyncSession, tenant_id: str, code: str) -> Decimal:
    start = int(code[:4])
    L = MODULES["PTX"].ledger
    value = await db.scalar(select(func.coalesce(func.sum(L.amount), 0)).where(
        L.tenant_id == tenant_id, L.txn_type == "PAYMENT", L.entry_date >= datetime.date(start, 4, 1),
        L.entry_date <= datetime.date(start + 1, 3, 31)))
    return -money(value or 0)


async def checklist(db: AsyncSession, ctx: FinContext, grant_year: str) -> Dict:
    conditions = await get_setting(db, ctx.tenant_id, "oversight.fcConditions")
    growth = await get_setting(db, ctx.tenant_id, "oversight.gsdpGrowth")
    publications = (await db.execute(select(FinPublication).where(FinPublication.tenant_id == ctx.tenant_id,
                                                                  FinPublication.status == "PUBLISHED"))).scalars().all()
    checks: Dict[str, FinFcCheck] = {}
    for c in (await db.execute(select(FinFcCheck).where(FinFcCheck.tenant_id == ctx.tenant_id, FinFcCheck.year_code == grant_year)
                               .order_by(FinFcCheck.checked_at))).scalars().all():
        checks[c.code] = c
    items = []
    for x in conditions:
        year = code_back(grant_year, x.get("back", 0))
        status, evidence, manual = "UNKNOWN", "", x["rule"] == "MANUAL"
        if manual:
            c = checks.get(x["code"])
            if c:
                status, evidence = "MET" if c.met else "NOT_MET", f"{c.evidence} ({c.checked_by.split('@')[0]})"
        elif x["rule"] in KINDS:
            found = next((p for p in publications if p.year_code == year and p.kind == x["rule"]), None)
            status = "MET" if found else "NOT_MET"
            evidence = f"Published {found.published_on.strftime('%d %b %Y')}" if found else f"{KINDS[x['rule']]} of {year} are not published"
        elif x["rule"] == "NATIONAL":
            found = next((p for p in publications if p.year_code == year and p.national_ref), None)
            status = "MET" if found else "NOT_MET"
            evidence = f"Acknowledgement {found.national_ref}" if found else f"No acknowledgement recorded for {year}"
        elif x["rule"] == "PT_GROWTH":
            now, before = await _collected(db, ctx.tenant_id, year), await _collected(db, ctx.tenant_id, code_back(year, 1))
            wanted = growth.get(year)
            if year >= current_code():
                evidence = f"{year} has not ended"
            elif before <= 0 or wanted is None:
                evidence = (f"No collections are on record for {code_back(year, 1)}" if before <= 0
                            else f"Enter the state's GSDP growth for {year}")
            else:
                grown = round(float((now - before) / before * 100), 1)
                status = "MET" if grown >= float(wanted) else "NOT_MET"
                evidence = f"Collections grew {grown}% against GSDP growth of {float(wanted)}%"
        items.append({"code": x["code"], "title": x["title"], "about": year, "manual": manual, "status": status, "evidence": evidence})
    return {"yearCode": grant_year, "items": items, "met": sum(1 for i in items if i["status"] == "MET"), "total": len(items),
            "gsdpGrowth": growth.get(code_back(grant_year, 1)), "growthYear": code_back(grant_year, 1),
            "can": {"manage": ctx.can("publication.prepare")}}


@router.get("/fc-checklist")
async def fc_checklist(year: Optional[str] = Query(None, pattern=r"^[0-9]{4}-[0-9]{2}$"), ctx: FinContext = Depends(fin_context),
                       db: AsyncSession = Depends(get_read_db)):
    """A short fixed list of conditions for one grant year."""
    ctx.require("publication.view")
    return await checklist(db, ctx, year or current_code())


@router.post("/fc-checklist/checks", status_code=201)
async def fc_check(payload: FcCheckIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.prepare")
    conditions = await get_setting(db, ctx.tenant_id, "oversight.fcConditions")
    if not any(x["code"] == payload.code and x["rule"] == "MANUAL" for x in conditions):
        raise bad_request("This condition is read from the register, not confirmed by hand.")
    db.add(FinFcCheck(tenant_id=ctx.tenant_id, checked_by=ctx.username, **payload.model_dump()))
    audit(db, ctx, "FC_CONDITION", "fc", None, None, {"year": payload.year_code, "code": payload.code, "met": payload.met})
    await db.commit()
    return await checklist(db, ctx, payload.year_code)


@router.put("/fc-checklist/growth")
async def fc_growth(payload: FcGrowthIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.prepare")
    growth = await get_setting(db, ctx.tenant_id, "oversight.gsdpGrowth")
    set_setting(db, ctx.tenant_id, "oversight.gsdpGrowth", {**growth, payload.year_code: float(payload.gsdp_growth)}, ctx.username,
                f"GSDP growth for {payload.year_code}")
    await db.commit()
    return {"yearCode": payload.year_code, "gsdpGrowth": float(payload.gsdp_growth)}

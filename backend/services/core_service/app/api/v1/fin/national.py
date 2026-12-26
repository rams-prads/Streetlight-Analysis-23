"""
The file for the national platform (FIN-FR-027). Published accounts are laid out under the three-digit major heads of the National
Municipal Accounts Manual, checked, and downloaded. The platform itself is not connected: someone uploads the file there and
records the reference, and later whether it was accepted or returned. Each file is kept exactly as it was sent.
"""
import hashlib
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, today
from app.db.fin_models import FinAccountHead, FinPublication, FinYear
from app.db.fin_office_models import FinNationalFiling
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import NationalAnswerIn, NationalIn, NationalSetupIn
from .common import FinContext, audit, csv_response, fin_context, get_setting, set_setting
from .publication import KINDS, OPINIONS, _publication, publication_detail
from .statements import build

router = APIRouter()
ZERO = Decimal("0.00")
TYPES = {"1": "INCOME", "2": "EXPENSE", "3": "LIABILITY", "4": "ASSET"}
SURPLUS = "310"  # a surplus not yet moved is part of the municipal fund
# the major heads of the National Municipal Accounts Manual; the same in every state
MAJOR_HEADS = {
    "110": "Tax revenue", "120": "Assigned revenues and compensations", "130": "Rental income from municipal properties",
    "140": "Fees and user charges", "150": "Sale and hire charges", "160": "Revenue grants, contributions and subsidies",
    "170": "Income from investments", "171": "Interest earned", "180": "Other income",
    "210": "Establishment expenses", "220": "Administrative expenses", "230": "Operations and maintenance",
    "240": "Interest and finance charges", "250": "Programme expenses", "260": "Revenue grants, contributions and subsidies given",
    "270": "Provisions and write-offs", "271": "Miscellaneous expenses", "272": "Depreciation", "290": "Transfers to funds",
    "310": "Municipal (general) fund", "311": "Earmarked funds", "312": "Reserves", "320": "Grants and contributions for specific purposes",
    "330": "Secured loans", "331": "Unsecured loans", "340": "Deposits received", "341": "Deposit works", "350": "Other liabilities",
    "360": "Provisions",
    "410": "Fixed assets", "411": "Accumulated depreciation", "412": "Capital work-in-progress", "420": "Investments - general fund",
    "421": "Investments - other funds", "430": "Stock in hand", "431": "Sundry debtors (receivables)",
    "432": "Provision against debtors", "440": "Prepaid expenses", "450": "Cash and bank balances",
    "460": "Loans, advances and deposits given", "461": "Provision against loans and advances", "470": "Other assets",
    "480": "Miscellaneous expenditure not written off",
}


def major_head(code: str, head_type: str, mapping: Dict[str, str]) -> Optional[str]:
    """The national head of an account: the longest entry of the city's own map that fits, else its first three digits."""
    own = max((k for k in mapping if code.startswith(k)), key=len, default=None)
    found = mapping[own] if own else code[:3]
    return found if found in MAJOR_HEADS and TYPES[found[0]] == head_type else None


# ------------------------------------------------------------------------------------------------
# Setup
# ------------------------------------------------------------------------------------------------

async def _setup(db: AsyncSession, ctx: FinContext) -> Dict:
    setup = await get_setting(db, ctx.tenant_id, "national.setup")
    heads = (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.is_posting.is_(True))
                              .order_by(FinAccountHead.code))).scalars().all()
    return {"cityCode": setup["cityCode"], "map": [{"account": k, "national": v, "nationalName": MAJOR_HEADS.get(v)} for k, v in sorted(setup["map"].items())],
            "heads": [{"code": k, "name": v, "headType": TYPES[k[0]]} for k, v in MAJOR_HEADS.items()],
            "unplaced": [{"code": h.code, "name": h.name, "headType": h.head_type} for h in heads if not major_head(h.code, h.head_type, setup["map"])],
            "can": {"manage": ctx.can("publication.prepare")}}


@router.get("/national-setup")
async def national_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("publication.view")
    return await _setup(db, ctx)


@router.put("/national-setup")
async def change_national_setup(payload: NationalSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.prepare")
    heads = (await db.execute(select(FinAccountHead.code, FinAccountHead.head_type).where(FinAccountHead.tenant_id == ctx.tenant_id))).all()
    for account, target in payload.map.items():
        kinds = {kind for code, kind in heads if code.startswith(account)} if account else set()
        if not kinds:
            raise bad_request(f"No account of the chart begins with {account or 'nothing'}.")
        if target not in MAJOR_HEADS:
            raise bad_request(f"{target} is not a head of the national manual.")
        if kinds != {TYPES[target[0]]}:
            raise bad_request(f"{account} cannot go under {target} {MAJOR_HEADS[target]}: they are different types of account.")
    before = await get_setting(db, ctx.tenant_id, "national.setup")
    value = {"cityCode": payload.city_code.upper(), "map": payload.map}
    set_setting(db, ctx.tenant_id, "national.setup", value, ctx.username, "National platform settings changed")
    audit(db, ctx, "NATIONAL_SETUP", "settings", None, before, value)
    await db.commit()
    return await _setup(db, ctx)


# ------------------------------------------------------------------------------------------------
# The file
# ------------------------------------------------------------------------------------------------

async def national_file(db: AsyncSession, ctx: FinContext, p: FinPublication, preview: bool = False) -> Dict:
    """The accounts of a publication under the national heads, and what stops them being sent. Read from what was published, not the books."""
    setup = await get_setting(db, ctx.tenant_id, "national.setup")
    statements = {s["kind"]: s for s in loads(p.snapshot_json, [])} if p.snapshot_json else {}
    rows: Dict[str, List[Decimal]] = {}
    problems: List[str] = []
    totals = {k: [ZERO, ZERO] for k in TYPES.values()}
    unplaced = []
    for kind in ("income-expenditure", "balance-sheet"):
        for section in statements.get(kind, {}).get("sections", []):
            for row in section["rows"]:
                # a row with no accounts under it is the surplus that has not been moved yet
                for account in row["accounts"] or [{**row, "code": row["code"] or None}]:
                    values = [Decimal(str(account["current"])), Decimal(str(account["previous"]))]
                    head = major_head(account["code"], section["key"], setup["map"]) if account["code"] else SURPLUS
                    totals[section["key"]] = [a + b for a, b in zip(totals[section["key"]], values)]
                    if head is None:
                        unplaced.append(f"{account['code']} {account['name']}")
                        continue
                    rows[head] = [a + b for a, b in zip(rows.get(head, [ZERO, ZERO]), values)]
    if p.status != "PUBLISHED" and not preview:
        problems.append("The accounts are not published yet.")
    if not setup["cityCode"]:
        problems.append("The city's code on the national platform is not set.")
    if unplaced:
        more = f" and {len(unplaced) - 5} more" if len(unplaced) > 5 else ""
        problems.append("No national head for " + ", ".join(unplaced[:5]) + more + ".")
    if statements and totals["ASSET"] != totals["LIABILITY"]:
        problems.append("The two sides of the balance sheet do not agree.")
    if not rows and not unplaced:
        problems.append("There are no figures in these accounts.")
    return {"cityCode": setup["cityCode"], "yearCode": p.year_code, "kind": p.kind, "kindName": KINDS[p.kind], "auditor": p.auditor,
            "opinionName": OPINIONS.get(p.opinion or ""), "auditedOn": p.audited_on.isoformat() if p.audited_on else None,
            "sample": any(s.get("sample") for s in statements.values()),
            "rows": [{"code": k, "name": MAJOR_HEADS[k], "headType": TYPES[k[0]], "current": float(v[0]), "previous": float(v[1])}
                     for k, v in sorted(rows.items())],
            "totals": {k: float(v[0]) for k, v in totals.items()}, "problems": problems}


async def _filings(db: AsyncSession, p: FinPublication) -> List[FinNationalFiling]:
    rows = list((await db.execute(select(FinNationalFiling).where(FinNationalFiling.publication_id == p.id)
                                  .order_by(FinNationalFiling.created_at.desc(), FinNationalFiling.sent_on.desc()))).scalars().all())
    if not rows and p.national_ref:  # its reference was recorded before filings were kept: it was sent, and has no file
        rows = [FinNationalFiling(tenant_id=p.tenant_id, publication_id=p.id, status="SENT", reference=p.national_ref, sent_on=p.national_on,
                                  sent_by=p.prepared_by)]
    return rows


async def national_view(db: AsyncSession, ctx: FinContext, p: FinPublication) -> Dict:
    filings = await _filings(db, p)
    last = filings[0].status if filings else None
    made = await national_file(db, ctx, p) if p.snapshot_json else None
    may = ctx.can("publication.prepare") and p.status == "PUBLISHED"
    return {"id": p.id, "yearCode": p.year_code, "kindName": KINDS[p.kind], "file": made, "state": last,
            "filings": [{"id": f.id, "status": f.status, "reference": f.reference, "sentOn": f.sent_on, "sentBy": f.sent_by, "answeredOn": f.answered_on,
                         "answeredBy": f.answered_by, "reason": f.reason, "hasFile": f.file_json is not None, "mark": (f.file_hash or "")[:12] or None}
                        for f in filings],
            "can": {"send": may and last not in ("SENT", "ACCEPTED") and not (made and made["problems"]), "answer": may and last == "SENT",
                    "setup": ctx.can("publication.prepare")}}


@router.get("/national-preview")
async def national_preview(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """What the file would hold if the running year ended today, so that accounts with no national head are found before it does."""
    ctx.require("publication.view")
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.start_date <= today(), FinYear.end_date >= today()))
    if year is None:
        raise bad_request("Set up the running financial year first.")
    statements = [await build(db, ctx, kind, year.id, None) for kind in ("income-expenditure", "balance-sheet")]
    made = await national_file(db, ctx, FinPublication(year_code=year.code, kind="PROVISIONAL", status="PREPARED", snapshot_json=dumps(statements)), preview=True)
    return {"id": None, "yearCode": year.code, "kindName": "This year so far", "file": {**made, "kindName": "This year so far"}, "state": None, "filings": [],
            "can": {"send": False, "answer": False, "setup": ctx.can("publication.prepare")}}


@router.get("/publications/{publication_id}/national")
async def get_national(publication_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("publication.view")
    return await national_view(db, ctx, await _publication(db, ctx, publication_id))


def _csv(f: Dict):
    notes = [f"City code {f['cityCode']}", f"{f['kindName']} {f['yearCode']}"]
    if f["auditor"]:
        notes.append(f"Audited by {f['auditor']}: {f['opinionName']}, {f['auditedOn']}")
    if f["sample"]:
        notes.insert(0, "SAMPLE CHART - not the city's official chart of accounts. Do not submit.")
    return csv_response(f"national-{f['kind'].lower()}-{f['yearCode']}.csv", ["city code", "year", "accounts", "national head", "name", "type", "current year", "previous year"],
                        [[f["cityCode"], f["yearCode"], f["kind"], r["code"], r["name"], r["headType"], f"{r['current']:.2f}", f"{r['previous']:.2f}"]
                         for r in f["rows"]], notes)


@router.get("/publications/{publication_id}/national/export")
async def export_national(publication_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("publication.view")
    p = await _publication(db, ctx, publication_id)
    if not p.snapshot_json:
        raise bad_request("These accounts were published elsewhere; there is no file here.")
    made = await national_file(db, ctx, p)
    if made["problems"]:
        raise conflict(" ".join(made["problems"]))
    return _csv(made)


@router.get("/national-filings/{filing_id}/export")
async def export_filing(filing_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The file exactly as it was sent."""
    ctx.require("publication.view")
    row = await db.scalar(select(FinNationalFiling).where(FinNationalFiling.tenant_id == ctx.tenant_id, FinNationalFiling.id == filing_id))
    if row is None or not row.file_json:
        raise not_found("No file was kept for this.")
    return _csv(loads(row.file_json))


async def send_national(db: AsyncSession, ctx: FinContext, p: FinPublication, payload: NationalIn) -> FinNationalFiling:
    if p.status != "PUBLISHED":
        raise conflict("Publish the accounts first.")
    if payload.submitted_on > today():
        raise bad_request("They cannot have been submitted in the future.")
    if p.published_on and payload.submitted_on < p.published_on:
        raise bad_request("They cannot have been submitted before they were published.")
    filings = await _filings(db, p)
    if filings and filings[0].status != "RETURNED":
        raise conflict("These accounts were already accepted." if filings[0].status == "ACCEPTED" else
                       "These accounts are already sent. Record the answer first.")
    made = await national_file(db, ctx, p) if p.snapshot_json else None
    if made and made["problems"]:
        raise conflict(" ".join(made["problems"]))
    text = dumps(made) if made else None
    row = FinNationalFiling(tenant_id=ctx.tenant_id, publication_id=p.id, file_json=text, reference=payload.reference, sent_on=payload.submitted_on,
                            file_hash=hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None, sent_by=ctx.username)
    db.add(row)
    p.national_ref, p.national_on = payload.reference, payload.submitted_on
    audit(db, ctx, "ACCOUNTS_NATIONAL", "publication", p.id, None, {"reference": payload.reference})
    await db.flush()
    return row


@router.post("/publications/{publication_id}/national")
async def send(publication_id: str, payload: NationalIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Records that the file was uploaded on the platform, with the reference it gave."""
    ctx.require("publication.prepare")
    p = await _publication(db, ctx, publication_id, lock=True)
    await send_national(db, ctx, p, payload)
    await db.commit()
    return await publication_detail(db, ctx, p)


async def answer_national(db: AsyncSession, ctx: FinContext, p: FinPublication, payload: NationalAnswerIn) -> None:
    filings = await _filings(db, p)
    if not filings or filings[0].status != "SENT":
        raise conflict("Nothing is waiting for an answer.")
    row = filings[0]
    db.add(row)
    if payload.answered_on > today() or payload.answered_on < row.sent_on:
        raise bad_request("The answer is dated from the day the accounts were sent up to today.")
    if not payload.accepted and len((payload.reason or "").strip()) < 5:
        raise bad_request("Say why they were returned.")
    row.status, row.answered_on, row.answered_by = "ACCEPTED" if payload.accepted else "RETURNED", payload.answered_on, ctx.username
    row.reason = payload.reason or None
    if not payload.accepted:  # returned accounts do not count as submitted
        p.national_ref = p.national_on = None
    audit(db, ctx, "NATIONAL_ANSWER", "publication", p.id, None, {"accepted": payload.accepted, "reason": payload.reason})
    await db.flush()


@router.post("/publications/{publication_id}/national/answer")
async def answer(publication_id: str, payload: NationalAnswerIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("publication.prepare")
    p = await _publication(db, ctx, publication_id, lock=True)
    await answer_national(db, ctx, p, payload)
    await db.commit()
    return await national_view(db, ctx, p)

"""
Grants (FIN-F06): the register of sanctions and releases, the expenditure charged to each grant by project and head, and
utilisation certificates. Money released sits as "unspent" (a liability) until expenditure is charged to the grant, when a
journal recognises that much as income (revenue grants) or as capital contribution (capital grants).
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinBankAccount, FinFunction, FinFund, FinGrant, FinGrantCertificate, FinGrantRelease, FinGrantUse, FinVoucher,
    FinVoucherLine,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import GrantIn, GrantUseIn, OptionalRemark, PeriodIn, ReasonBody, ReleaseIn
from .common import FinContext, audit, csv_response, fin_context, get_setting, next_number
from .links import ZERO, bank_of, entry, head_of, named, propose, state_of, vouchers_by_id, voucher_ref
from .masters import spendable_heads
from .vouchers import POSTED_HOOKS, REVERSAL_GUARDS

router = APIRouter()
SOURCES = {"CENTRAL": "Central government", "STATE": "State government", "OTHER": "Other"}


async def _grant(db: AsyncSession, ctx: FinContext, grant_id: str, lock: bool = False) -> FinGrant:
    stmt = select(FinGrant).where(FinGrant.tenant_id == ctx.tenant_id, FinGrant.id == grant_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This grant was not found.")
    return row


async def _parts(db: AsyncSession, grant_ids: List[str]):
    releases = (await db.execute(select(FinGrantRelease).where(FinGrantRelease.grant_id.in_(grant_ids or [""]))
                                 .order_by(FinGrantRelease.release_date, FinGrantRelease.created_at))).scalars().all()
    uses = (await db.execute(select(FinGrantUse).where(FinGrantUse.grant_id.in_(grant_ids or [""]))
                             .order_by(FinGrantUse.created_at))).scalars().all()
    vouchers = await vouchers_by_id(db, [x.voucher_id for x in releases] + [x.voucher_id for x in uses])
    return releases, uses, vouchers


def _figures(grant: FinGrant, releases, uses, vouchers) -> Dict:
    def total(rows, state):
        return sum((x.amount for x in rows if x.grant_id == grant.id and state_of(vouchers.get(x.voucher_id)) == state), ZERO)

    released, used = total(releases, "posted"), total(uses, "posted")
    return {"released": released, "releaseWaiting": total(releases, "waiting"), "used": used, "useWaiting": total(uses, "waiting"),
            "unspent": released - used}


def _row(grant: FinGrant, fund: FinFund, figures: Dict) -> Dict:
    return {"id": grant.id, "grantNo": grant.grant_no, "name": grant.name, "source": grant.source, "sourceName": SOURCES[grant.source],
            "nature": grant.nature, "sanctionRef": grant.sanction_ref, "sanctionDate": grant.sanction_date, "amount": float(grant.amount),
            "fundCode": fund.code, "validUntil": grant.valid_until, "status": grant.status,
            "lapsed": bool(grant.valid_until and grant.valid_until < today() and grant.status == "ACTIVE"),
            **{k: float(v) for k, v in figures.items()}}


@router.get("/grants")
async def list_grants(search: Optional[str] = Query(None), status: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                      limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("grants.view")
    stmt = select(FinGrant, FinFund).join(FinFund, FinFund.id == FinGrant.fund_id).where(FinGrant.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinGrant.grant_no.ilike(like), FinGrant.name.ilike(like), FinGrant.sanction_ref.ilike(like)))
    if status:
        stmt = stmt.where(FinGrant.status == status)
    rows, total = await paginate(db, stmt.order_by(FinGrant.sanction_date.desc(), FinGrant.grant_no), skip, limit)
    releases, uses, vouchers = await _parts(db, [g.id for g, _ in rows])
    return page([_row(g, f, _figures(g, releases, uses, vouchers)) for g, f in rows], total, skip, limit)


async def make_grant(db: AsyncSession, ctx: FinContext, p: GrantIn) -> FinGrant:
    bank = await bank_of(db, ctx, p.bank_account_id)
    await head_of(db, ctx, p.unspent_head_id, "the liability account unspent money sits in", "LIABILITY")
    if p.nature == "REVENUE":
        await head_of(db, ctx, p.used_head_id, "the income account for a revenue grant", "INCOME")
    else:
        await head_of(db, ctx, p.used_head_id, "the capital contribution account for a capital grant", "LIABILITY")
    if p.used_head_id == p.unspent_head_id:
        raise bad_request("Unspent and used money need different accounts.")
    if p.sanction_date > today():
        raise bad_request("The sanction cannot be dated in the future.")
    grant = FinGrant(tenant_id=ctx.tenant_id, grant_no=f"GR-{await next_number(db, ctx.tenant_id, 'grant'):05d}", fund_id=bank.fund_id,
                     created_by=ctx.username, **p.model_dump())
    db.add(grant)
    await db.flush()
    audit(db, ctx, "GRANT_RECORDED", "grant", grant.id, None, {"grantNo": grant.grant_no, "amount": float(grant.amount)})
    return grant


async def detail(db: AsyncSession, ctx: FinContext, grant: FinGrant) -> Dict:
    fund = await db.scalar(select(FinFund).where(FinFund.id == grant.fund_id))
    releases, uses, vouchers = await _parts(db, [grant.id])
    lines = {}
    if uses:
        found = await db.execute(select(FinVoucherLine, FinAccountHead, FinVoucher).join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
                                 .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                                 .where(FinVoucherLine.id.in_([u.voucher_line_id for u in uses])))
        lines = {x.id: (head, v) for x, head, v in found.all()}
    heads = await named(db, FinAccountHead, [grant.unspent_head_id, grant.used_head_id])
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.id == grant.bank_account_id))
    certificates = (await db.execute(select(FinGrantCertificate).where(FinGrantCertificate.grant_id == grant.id)
                                     .order_by(FinGrantCertificate.prepared_at.desc()))).scalars().all()
    figures = _figures(grant, releases, uses, vouchers)
    live = grant.status == "ACTIVE" and ctx.can("grants.manage")
    return {**_row(grant, fund, figures), "conditions": grant.conditions, "fundName": fund.name,
            "bankLabel": f"{bank.bank_name} ····{bank.account_number[-4:]}",
            "unspentAccount": f"{heads[grant.unspent_head_id].code} {heads[grant.unspent_head_id].name}",
            "usedAccount": f"{heads[grant.used_head_id].code} {heads[grant.used_head_id].name}",
            "releases": [{"id": r.id, "date": r.release_date, "amount": float(r.amount), "reference": r.reference,
                          "voucher": voucher_ref(vouchers.get(r.voucher_id)), "state": state_of(vouchers.get(r.voucher_id))} for r in releases],
            "uses": [{"id": u.id, "project": u.project, "amount": float(u.amount), "accountName": lines[u.voucher_line_id][0].name,
                      "spentOn": lines[u.voucher_line_id][1].voucher_date, "spentVoucher": lines[u.voucher_line_id][1].voucher_no,
                      "voucher": voucher_ref(vouchers.get(u.voucher_id)), "state": state_of(vouchers.get(u.voucher_id))} for u in uses],
            "certificates": [_certificate(ctx, c) for c in certificates],
            "can": {"release": live, "use": live, "certify": ctx.can("grants.manage") or ctx.can("grants.certify"),
                    "close": grant.status == "ACTIVE" and ctx.can("grants.certify")}}


@router.get("/grants/{grant_id}")
async def get_grant(grant_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("grants.view")
    return await detail(db, ctx, await _grant(db, ctx, grant_id))


@router.post("/grants", status_code=201)
async def add_grant(payload: GrantIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("grants.manage")
    grant = await make_grant(db, ctx, payload)
    await db.commit()
    return await detail(db, ctx, grant)


async def release(db: AsyncSession, ctx: FinContext, grant: FinGrant, p: ReleaseIn) -> Optional[FinVoucher]:
    if grant.status != "ACTIVE":
        raise conflict("This grant is closed.")
    releases, uses, vouchers = await _parts(db, [grant.id])
    figures = _figures(grant, releases, uses, vouchers)
    left = grant.amount - figures["released"] - figures["releaseWaiting"]
    if money(p.amount) > left:
        raise bad_request(f"Only ₹{max(left, ZERO):,.2f} of the sanction is still to be released.")
    if p.release_date < grant.sanction_date or p.release_date > today():
        raise bad_request("A release is dated from the sanction up to today.")
    voucher = None
    if not p.already_in_books:
        bank = await bank_of(db, ctx, grant.bank_account_id)
        function = await db.scalar(select(FinFunction.id).where(FinFunction.tenant_id == ctx.tenant_id, FinFunction.is_active.is_(True))
                                   .order_by(FinFunction.code).limit(1))
        voucher = await propose(db, ctx, source="GRANT", kind="RECEIPT", fund_id=grant.fund_id, when=p.release_date, reference=p.reference,
                                narration=f"Grant {grant.grant_no} release: {grant.name}",
                                lines=[entry(bank.account_head_id, function, debit=p.amount), entry(grant.unspent_head_id, function, credit=p.amount)])
    db.add(FinGrantRelease(tenant_id=ctx.tenant_id, grant_id=grant.id, release_date=p.release_date, amount=money(p.amount),
                           reference=p.reference, voucher_id=voucher.id if voucher else None, created_by=ctx.username))
    audit(db, ctx, "GRANT_RELEASE", "grant", grant.id, None, {"amount": float(p.amount), "reference": p.reference})
    await db.flush()
    return voucher


@router.post("/grants/{grant_id}/releases", status_code=201)
async def add_release(grant_id: str, payload: ReleaseIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("grants.manage")
    grant = await _grant(db, ctx, grant_id, lock=True)
    await release(db, ctx, grant, payload)
    await db.commit()
    return await detail(db, ctx, grant)


async def _charged(db: AsyncSession, ctx: FinContext) -> List[str]:
    """Expenditure lines already charged to some grant (a discarded or reversed charge frees the line)."""
    uses = (await db.execute(select(FinGrantUse).where(FinGrantUse.tenant_id == ctx.tenant_id))).scalars().all()
    vouchers = await vouchers_by_id(db, [u.voucher_id for u in uses])
    return [u.voucher_line_id for u in uses if state_of(vouchers.get(u.voucher_id)) != "gone"]


def _spending(ctx: FinContext, grant: FinGrant, taken: List[str]):
    """Posted expenditure and capital spending of the grant's fund that no grant has claimed."""
    return (select(FinVoucherLine, FinVoucher, FinAccountHead).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
            .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.fund_id == grant.fund_id,
                   FinVoucher.voucher_type.notin_(("OPENING", "CLOSING")), FinVoucher.reversal_of_id.is_(None),
                   FinVoucher.reversed_by_id.is_(None), FinVoucherLine.debit > 0, spendable_heads(),
                   FinVoucher.voucher_date >= grant.sanction_date, FinVoucherLine.id.notin_(taken or [""])))


@router.get("/grants/{grant_id}/spending")
async def spending(grant_id: str, search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                   ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("grants.view")
    grant = await _grant(db, ctx, grant_id)
    stmt = _spending(ctx, grant, await _charged(db, ctx))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinVoucher.voucher_no.ilike(like), FinVoucher.narration.ilike(like), FinAccountHead.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinVoucher.voucher_date.desc(), FinVoucher.voucher_no), skip, limit)
    return page([{"id": line.id, "date": v.voucher_date, "voucherNo": v.voucher_no, "narration": v.narration, "accountName": head.name,
                  "amount": float(line.debit)} for line, v, head in rows], total, skip, limit)


async def charge(db: AsyncSession, ctx: FinContext, grant: FinGrant, p: GrantUseIn) -> FinVoucher:
    if grant.status != "ACTIVE":
        raise conflict("This grant is closed.")
    ids = list(dict.fromkeys(p.voucher_line_ids))
    found = (await db.execute(_spending(ctx, grant, await _charged(db, ctx)).where(FinVoucherLine.id.in_(ids)))).all()
    if len(found) != len(ids):
        raise conflict("Something chosen is no longer free to charge to this grant. Refresh and choose again.")
    releases, uses, vouchers = await _parts(db, [grant.id])
    figures = _figures(grant, releases, uses, vouchers)
    available = figures["released"] - figures["used"] - figures["useWaiting"]
    total = sum((line.debit for line, _, _ in found), ZERO)
    if total > available:
        raise bad_request(f"The spending chosen is ₹{total:,.2f} but only ₹{max(available, ZERO):,.2f} of released money is unspent.")
    by_function: Dict[str, Decimal] = {}
    for line, _, _ in found:
        by_function[line.function_id] = by_function.get(line.function_id, ZERO) + line.debit
    lines = []
    for function, amount in by_function.items():
        lines += [entry(grant.unspent_head_id, function, debit=amount), entry(grant.used_head_id, function, credit=amount)]
    voucher = await propose(db, ctx, source="GRANT", kind="JOURNAL", fund_id=grant.fund_id, when=today(), reference=grant.grant_no,
                            narration=f"Grant {grant.grant_no} used on {p.project}", lines=lines)
    for line, _, _ in found:
        db.add(FinGrantUse(tenant_id=ctx.tenant_id, grant_id=grant.id, voucher_line_id=line.id, amount=line.debit, project=p.project,
                           voucher_id=voucher.id, created_by=ctx.username))
    audit(db, ctx, "GRANT_USED", "grant", grant.id, None, {"amount": float(total), "project": p.project})
    await db.flush()
    return voucher


@router.post("/grants/{grant_id}/uses", status_code=201)
async def add_use(grant_id: str, payload: GrantUseIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("grants.manage")
    grant = await _grant(db, ctx, grant_id, lock=True)
    await charge(db, ctx, grant, payload)
    await db.commit()
    return await detail(db, ctx, grant)


@router.post("/grants/{grant_id}/close")
async def close_grant(grant_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("grants.certify")
    grant = await _grant(db, ctx, grant_id, lock=True)
    releases, uses, vouchers = await _parts(db, [grant.id])
    figures = _figures(grant, releases, uses, vouchers)
    if grant.status != "ACTIVE":
        raise conflict("This grant is already closed.")
    if figures["releaseWaiting"] or figures["useWaiting"]:
        raise conflict("Vouchers of this grant are still waiting for approval.")
    grant.status = "CLOSED"
    audit(db, ctx, "GRANT_CLOSED", "grant", grant.id, None, {"reason": payload.reason, "unspent": float(figures["unspent"])})
    await db.commit()
    return await detail(db, ctx, grant)


# ------------------------------------------------------------------------------------------------
# Utilisation certificates
# ------------------------------------------------------------------------------------------------

def _certificate(ctx: FinContext, c: FinGrantCertificate) -> Dict:
    mine = c.prepared_by == ctx.username
    waiting = c.status == "PREPARED"
    return {"id": c.id, "number": c.number, "from": c.date_from, "to": c.date_to, "status": c.status, "preparedBy": c.prepared_by,
            "decidedBy": c.decided_by, "remark": c.remark, "figures": loads(c.snapshot_json, {}),
            "canApprove": waiting and ctx.can("grants.certify") and not mine, "canReject": waiting and (mine or ctx.can("grants.certify"))}


async def certificate_figures(db: AsyncSession, grant: FinGrant, date_from: datetime.date, date_to: datetime.date) -> Dict:
    releases, uses, vouchers = await _parts(db, [grant.id])
    posted_releases = [r for r in releases if state_of(vouchers.get(r.voucher_id)) == "posted"]
    posted_uses = [u for u in uses if state_of(vouchers.get(u.voucher_id)) == "posted"]
    spent_lines = {}
    if posted_uses:
        found = await db.execute(select(FinVoucherLine.id, FinVoucher.voucher_date, FinVoucher.voucher_no, FinAccountHead.code, FinAccountHead.name)
                                 .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                                 .join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
                                 .where(FinVoucherLine.id.in_([u.voucher_line_id for u in posted_uses])))
        spent_lines = {r[0]: r for r in found.all()}
    # utilisation is dated by when the money was spent, not when it was charged to the grant
    when = {u.id: spent_lines[u.voucher_line_id][1] for u in posted_uses}
    opening = sum((r.amount for r in posted_releases if r.release_date < date_from), ZERO) - \
        sum((u.amount for u in posted_uses if when[u.id] < date_from), ZERO)
    received = [r for r in posted_releases if date_from <= r.release_date <= date_to]
    spent = [u for u in posted_uses if date_from <= when[u.id] <= date_to]
    items = [{"project": u.project, "account": f"{spent_lines[u.voucher_line_id][3]} {spent_lines[u.voucher_line_id][4]}",
              "voucherNo": spent_lines[u.voucher_line_id][2], "date": str(when[u.id]), "amount": float(u.amount)} for u in spent]
    total_in, total_out = sum((r.amount for r in received), ZERO), sum((u.amount for u in spent), ZERO)
    return {"sanctioned": float(grant.amount), "opening": float(opening), "received": float(total_in), "utilised": float(total_out),
            "unspent": float(opening + total_in - total_out),
            "releases": [{"date": str(r.release_date), "reference": r.reference, "amount": float(r.amount)} for r in received],
            "spending": sorted(items, key=lambda x: (x["project"], x["date"]))}


@router.post("/grants/{grant_id}/certificates", status_code=201)
async def prepare_certificate(grant_id: str, payload: PeriodIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("grants.manage")
    grant = await _grant(db, ctx, grant_id, lock=True)
    if payload.date_from > payload.date_to or payload.date_to > today():
        raise bad_request("Choose a period that has started and does not run past today.")
    figures = await certificate_figures(db, grant, payload.date_from, payload.date_to)
    if not figures["received"] and not figures["utilised"] and not figures["opening"]:
        raise bad_request("Nothing was received, held or used under this grant in that period.")
    row = FinGrantCertificate(tenant_id=ctx.tenant_id, grant_id=grant.id, number=f"UC-{await next_number(db, ctx.tenant_id, 'certificate'):05d}",
                              date_from=payload.date_from, date_to=payload.date_to, snapshot_json=dumps(figures), prepared_by=ctx.username)
    db.add(row)
    audit(db, ctx, "CERTIFICATE_PREPARED", "grant", grant.id, None, {"number": row.number})
    await db.commit()
    return await detail(db, ctx, grant)


async def _cert(db: AsyncSession, ctx: FinContext, cert_id: str) -> FinGrantCertificate:
    row = await db.scalar(select(FinGrantCertificate).where(FinGrantCertificate.tenant_id == ctx.tenant_id, FinGrantCertificate.id == cert_id)
                          .with_for_update())
    if row is None:
        raise not_found("This certificate was not found.")
    return row


@router.post("/grant-certificates/{cert_id}/approve")
async def approve_certificate(cert_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("grants.certify")
    row = await _cert(db, ctx, cert_id)
    if row.status != "PREPARED":
        raise conflict("This certificate is not waiting for approval.")
    if row.prepared_by == ctx.username:
        raise forbidden("You prepared this certificate, so someone else approves it.")
    grant = await _grant(db, ctx, row.grant_id)
    if loads(row.snapshot_json) != loads(dumps(await certificate_figures(db, grant, row.date_from, row.date_to))):
        raise conflict("The grant's figures have changed since this was prepared. Send it back and prepare it again.")
    row.status, row.decided_by, row.decided_at, row.remark = "APPROVED", ctx.username, utcnow(), payload.remark
    audit(db, ctx, "CERTIFICATE_APPROVED", "grant", grant.id, None, {"number": row.number})
    await db.commit()
    return await detail(db, ctx, grant)


@router.post("/grant-certificates/{cert_id}/reject")
async def reject_certificate(cert_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    row = await _cert(db, ctx, cert_id)
    if row.status != "PREPARED":
        raise conflict("This certificate is not waiting for approval.")
    if row.prepared_by != ctx.username:
        ctx.require("grants.certify")
    row.status, row.decided_by, row.decided_at, row.remark = "REJECTED", ctx.username, utcnow(), payload.reason
    grant = await _grant(db, ctx, row.grant_id)
    audit(db, ctx, "CERTIFICATE_SENT_BACK", "grant", grant.id, None, {"number": row.number, "reason": payload.reason})
    await db.commit()
    return await detail(db, ctx, grant)


@router.get("/grant-certificates/{cert_id}/export")
async def export_certificate(cert_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("grants.view")
    row = await db.scalar(select(FinGrantCertificate).where(FinGrantCertificate.tenant_id == ctx.tenant_id, FinGrantCertificate.id == cert_id))
    if row is None:
        raise not_found("This certificate was not found.")
    grant = await _grant(db, ctx, row.grant_id)
    f = loads(row.snapshot_json, {})
    notes = (["SAMPLE CHART - not the city's official chart of accounts"] if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE" else []) + [
        f"Utilisation certificate {row.number}: {grant.grant_no} {grant.name}", f"Sanction {grant.sanction_ref} of {grant.sanction_date}",
        f"Period {row.date_from} to {row.date_to}",
        f"Status {row.status}; prepared by {row.prepared_by}" + (f"; approved by {row.decided_by}" if row.status == "APPROVED" else ""),
        "The state's own certificate format and signature are still needed."]
    body = [["Sanctioned", "", "", "", f"{f['sanctioned']:.2f}"], ["Unspent at the start", "", "", "", f"{f['opening']:.2f}"],
            ["Received in the period", "", "", "", f"{f['received']:.2f}"], ["Utilised in the period", "", "", "", f"{f['utilised']:.2f}"],
            ["Unspent at the end", "", "", "", f"{f['unspent']:.2f}"], ["", "", "", "", ""]]
    body += [["Release", r["date"], r["reference"], "", f"{r['amount']:.2f}"] for r in f["releases"]]
    body += [[x["project"], x["date"], x["voucherNo"], x["account"], f"{x['amount']:.2f}"] for x in f["spending"]]
    return csv_response(f"utilisation-{row.number}.csv", ["particulars", "date", "reference", "account", "amount"], body, notes)


# ------------------------------------------------------------------------------------------------
# Keeping the grant honest when vouchers are reversed
# ------------------------------------------------------------------------------------------------

async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    line_ids = select(FinVoucherLine.id).where(FinVoucherLine.voucher_id == voucher.id)
    uses = (await db.execute(select(FinGrantUse).where(FinGrantUse.tenant_id == ctx.tenant_id, FinGrantUse.voucher_line_id.in_(line_ids)))).scalars().all()
    vouchers = await vouchers_by_id(db, [u.voucher_id for u in uses])
    if any(state_of(vouchers.get(u.voucher_id)) != "gone" for u in uses):
        return "Spending in this voucher is charged to a grant. Reverse or discard the grant charge first."
    mine = await db.scalar(select(FinGrantRelease).where(FinGrantRelease.tenant_id == ctx.tenant_id, FinGrantRelease.voucher_id == voucher.id))
    if mine is not None:
        releases, all_uses, seen = await _parts(db, [mine.grant_id])
        figures = _figures(await _grant(db, ctx, mine.grant_id), [r for r in releases if r.id != mine.id], all_uses, seen)
        if figures["released"] < figures["used"] + figures["useWaiting"]:
            return "Money of this release has already been charged as spent. Reverse that first."
    return None


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    if voucher.reversal_of_id:
        original = await db.scalar(select(FinVoucher).where(FinVoucher.id == voucher.reversal_of_id))
        if original is not None and original.source_module == "GRANT":
            return
        reason = original is not None and await _reversal_guard(db, ctx, original)
        if reason:  # something was charged while the reversal waited
            raise conflict(reason)


REVERSAL_GUARDS.append(_reversal_guard)
POSTED_HOOKS.append(_on_posted)

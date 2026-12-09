"""
GST (FIN-F19, F20, F21): the city's registration, how each service is treated, tax invoices posted to the books, input tax
credit claimed from bills and checked against supplier returns, monthly returns prepared from the ledger with their payment,
and certificates for tax deducted from suppliers.

No connection to the GST network or the e-invoice portal is built (E-26): returns are exported or typed there by hand, and the
invoice registration number and acknowledgement are entered afterwards.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS, gst_split, gstin_problem, set_off
from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinBill, FinBillDeduction, FinBillLine, FinFund, FinGstDue, FinGstFiling, FinGstService, FinInputCredit,
    FinPayment, FinPaymentItem, FinTaxInvoice, FinTaxReceipt, FinTdsCertificate, FinVendor, FinVoucher, FinVoucherLine,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import (
    CertificateIn, CreditIn, CreditMatchIn, FilingIn, GstServiceIn, GstSetupIn, IrnIn, TaxInvoiceIn, TaxReceiptIn,
)
from .common import FinContext, audit, csv_response, fin_context, get_setting, next_number, read_csv, set_setting
from .links import ZERO, entry, function_of, fund_of, head_of, month_name, named, propose, setup_view, state_of, voucher_ref, vouchers_by_id
from .masters import module_balance_heads
from .payments import STILL_PAYABLE, WAITING, _like, _taken
from .vouchers import REVERSAL_GUARDS

router = APIRouter()
SETUP_KEYS = ("cgstHeadId", "sgstHeadId", "igstHeadId", "receivableHeadId", "creditHeadId")
TAXES = ("IGST", "CGST", "SGST")
TREATMENTS = {"EXEMPT": "Exempt", "FORWARD": "Tax charged by the city", "REVERSE": "Tax payable by the recipient (reverse charge)"}


def _month_bounds(month: str):
    year, number = (int(x) for x in month.split("-"))
    first = datetime.date(year, number, 1)
    return first, (first + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)


# ------------------------------------------------------------------------------------------------
# Registration and services
# ------------------------------------------------------------------------------------------------

async def _setup(db: AsyncSession, ctx: FinContext) -> Dict:
    value = await get_setting(db, ctx.tenant_id, "gst.setup") or {}
    if not value.get("gstin"):
        raise bad_request("Set up the GST registration first.")
    return value


@router.get("/gst/setup")
async def gst_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    return await setup_view(db, ctx, "gst.setup", SETUP_KEYS)


@router.put("/gst/setup")
async def save_gst_setup(payload: GstSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.setup")
    gstin = payload.gstin.upper()
    if gstin_problem(gstin):
        raise bad_request(gstin_problem(gstin))
    for head_id in (payload.cgst_head_id, payload.sgst_head_id, payload.igst_head_id):
        await head_of(db, ctx, head_id, "a liability account for each tax", "LIABILITY")
    await head_of(db, ctx, payload.receivable_head_id, "the account invoices are owed in", "ASSET")
    await head_of(db, ctx, payload.credit_head_id, "the input tax credit account", "ASSET")
    held = set((await db.execute(module_balance_heads(ctx.tenant_id))).scalars().all())
    if payload.receivable_head_id in held:
        raise bad_request("That receivable holds a module's balances. Invoices need their own account.")
    ids = [payload.cgst_head_id, payload.sgst_head_id, payload.igst_head_id, payload.receivable_head_id, payload.credit_head_id]
    if len(set(ids)) != len(ids):
        raise bad_request("Each of these needs its own account.")
    value = {**payload.model_dump(by_alias=True), "gstin": gstin}
    set_setting(db, ctx.tenant_id, "gst.setup", value, ctx.username, "GST registration changed")
    audit(db, ctx, "GST_SETUP", "settings", None, None, {"gstin": gstin})
    await db.commit()
    return await setup_view(db, ctx, "gst.setup", SETUP_KEYS)


def _service(s: FinGstService, head: FinAccountHead, fund: FinFund) -> Dict:
    return {"id": s.id, "code": s.code, "name": s.name, "sac": s.sac, "treatment": s.treatment, "treatmentName": TREATMENTS[s.treatment],
            "rate": float(s.rate), "incomeHead": {"id": head.id, "code": head.code, "name": head.name}, "fundId": s.fund_id,
            "fundCode": fund.code, "functionId": s.function_id, "isActive": s.is_active}


@router.get("/gst/services")
async def list_services(search: Optional[str] = Query(None), active_only: bool = Query(False, alias="activeOnly"), skip: int = Query(0, ge=0),
                        limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    stmt = (select(FinGstService, FinAccountHead, FinFund).join(FinAccountHead, FinAccountHead.id == FinGstService.income_head_id)
            .join(FinFund, FinFund.id == FinGstService.fund_id).where(FinGstService.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinGstService.code.ilike(like), FinGstService.name.ilike(like), FinGstService.sac.ilike(like)))
    if active_only:
        stmt = stmt.where(FinGstService.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(FinGstService.code), skip, limit)
    return page([_service(*r) for r in rows], total, skip, limit)


async def save_service(db: AsyncSession, ctx: FinContext, p: GstServiceIn, row: Optional[FinGstService] = None) -> FinGstService:
    await head_of(db, ctx, p.income_head_id, "the income account", "INCOME")
    await fund_of(db, ctx, p.fund_id)
    await function_of(db, ctx, p.function_id)
    if p.treatment == "EXEMPT" and p.rate:
        raise bad_request("An exempt service carries no rate.")
    if p.treatment != "EXEMPT" and not p.rate:
        raise bad_request("Give the rate of tax.")
    code = p.code.upper()
    stmt = select(FinGstService.id).where(FinGstService.tenant_id == ctx.tenant_id, FinGstService.code == code)
    if row:
        stmt = stmt.where(FinGstService.id != row.id)
    if await db.scalar(stmt):
        raise conflict(f"Service {code} already exists.")
    if row is None:
        row = FinGstService(tenant_id=ctx.tenant_id)
        db.add(row)
    for key, value in p.model_dump().items():
        setattr(row, key, value)
    row.code = code
    await db.flush()
    audit(db, ctx, "GST_SERVICE", "gst_service", row.id, None, {"code": code, "treatment": p.treatment, "rate": float(p.rate)})
    return row


@router.post("/gst/services", status_code=201)
async def add_service(payload: GstServiceIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.setup")
    row = await save_service(db, ctx, payload)
    await db.commit()
    return {"id": row.id}


@router.put("/gst/services/{service_id}")
async def change_service(service_id: str, payload: GstServiceIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """A change applies to invoices raised from now on."""
    ctx.require("gst.setup")
    row = await db.scalar(select(FinGstService).where(FinGstService.tenant_id == ctx.tenant_id, FinGstService.id == service_id))
    if row is None:
        raise not_found("This service was not found.")
    await save_service(db, ctx, payload, row)
    await db.commit()
    return {"id": row.id}


# ------------------------------------------------------------------------------------------------
# Tax invoices
# ------------------------------------------------------------------------------------------------

async def _invoice_parts(db: AsyncSession, invoices: List[FinTaxInvoice]):
    receipts = (await db.execute(select(FinTaxReceipt).where(FinTaxReceipt.invoice_id.in_([x.id for x in invoices] or [""]))
                                 .order_by(FinTaxReceipt.received_on))).scalars().all()
    return receipts, await vouchers_by_id(db, [x.voucher_id for x in invoices] + [r.voucher_id for r in receipts])


INVOICE_STATE = {"posted": "ISSUED", "waiting": "WAITING", "gone": "CANCELLED"}


def _invoice(x: FinTaxInvoice, service: FinGstService, receipts, vouchers) -> Dict:
    mine = [r for r in receipts if r.invoice_id == x.id]
    received = sum((r.amount for r in mine if state_of(vouchers.get(r.voucher_id)) == "posted"), ZERO)
    pending = sum((r.amount for r in mine if state_of(vouchers.get(r.voucher_id)) == "waiting"), ZERO)
    status = INVOICE_STATE[state_of(vouchers.get(x.voucher_id))]
    return {"id": x.id, "invoiceNo": x.invoice_no, "invoiceDate": x.invoice_date, "serviceName": service.name, "sac": x.sac,
            "treatment": x.treatment, "rate": float(x.rate), "recipientName": x.recipient_name, "recipientGstin": x.recipient_gstin,
            "placeOfSupply": x.place_of_supply, "taxable": float(x.taxable), "cgst": float(x.cgst), "sgst": float(x.sgst), "igst": float(x.igst),
            "total": float(x.total), "received": float(received), "receiptWaiting": float(pending),
            "outstanding": float(x.total - received) if status == "ISSUED" else 0.0, "status": status, "moduleRef": x.module_ref, "irn": x.irn}


@router.get("/gst/invoices")
async def list_invoices(search: Optional[str] = Query(None), month: Optional[str] = Query(None, pattern=r"^[0-9]{4}-[0-9]{2}$"),
                        skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    stmt = (select(FinTaxInvoice, FinGstService).join(FinGstService, FinGstService.id == FinTaxInvoice.service_id)
            .where(FinTaxInvoice.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinTaxInvoice.invoice_no.ilike(like), FinTaxInvoice.recipient_name.ilike(like),
                              FinTaxInvoice.recipient_gstin.ilike(like), FinTaxInvoice.module_ref.ilike(like)))
    if month:
        first, last = _month_bounds(month)
        stmt = stmt.where(FinTaxInvoice.invoice_date >= first, FinTaxInvoice.invoice_date <= last)
    rows, total = await paginate(db, stmt.order_by(FinTaxInvoice.invoice_no.desc()), skip, limit)
    receipts, vouchers = await _invoice_parts(db, [x for x, _ in rows])
    return page([_invoice(x, s, receipts, vouchers) for x, s in rows], total, skip, limit)


async def _one_invoice(db: AsyncSession, ctx: FinContext, invoice_id: str, lock: bool = False) -> FinTaxInvoice:
    stmt = select(FinTaxInvoice).where(FinTaxInvoice.tenant_id == ctx.tenant_id, FinTaxInvoice.id == invoice_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This invoice was not found.")
    return row


async def invoice_detail(db: AsyncSession, ctx: FinContext, x: FinTaxInvoice) -> Dict:
    service = await db.scalar(select(FinGstService).where(FinGstService.id == x.service_id))
    receipts, vouchers = await _invoice_parts(db, [x])
    row = _invoice(x, service, receipts, vouchers)
    setup = await get_setting(db, ctx.tenant_id, "gst.setup") or {}
    return {**row, "description": x.description, "treatmentName": TREATMENTS[x.treatment], "supplierGstin": setup.get("gstin"),
            "supplierName": setup.get("legalName"), "eInvoiceDue": bool(setup.get("eInvoice") and x.recipient_gstin and not x.irn),
            "voucher": voucher_ref(vouchers.get(x.voucher_id)),
            "receipts": [{"date": r.received_on, "amount": float(r.amount), "voucher": voucher_ref(vouchers.get(r.voucher_id)),
                          "state": state_of(vouchers.get(r.voucher_id))} for r in receipts],
            "can": {"receive": row["status"] == "ISSUED" and row["outstanding"] - row["receiptWaiting"] > 0 and ctx.can("gst.manage"),
                    "irn": row["status"] == "ISSUED" and ctx.can("gst.manage")}}


@router.get("/gst/invoices/{invoice_id}")
async def get_invoice(invoice_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    return await invoice_detail(db, ctx, await _one_invoice(db, ctx, invoice_id))


async def raise_invoice(db: AsyncSession, ctx: FinContext, p: TaxInvoiceIn) -> FinTaxInvoice:
    setup = await _setup(db, ctx)
    service = await db.scalar(select(FinGstService).where(FinGstService.tenant_id == ctx.tenant_id, FinGstService.id == p.service_id,
                                                          FinGstService.is_active.is_(True)))
    if service is None:
        raise bad_request("Choose a service that is in use.")
    gstin = (p.recipient_gstin or "").strip().upper() or None
    if gstin and gstin_problem(gstin):
        raise bad_request(gstin_problem(gstin))
    if service.treatment == "REVERSE" and not gstin:
        raise bad_request("Under reverse charge the recipient is registered: give their GSTIN.")
    own = setup["gstin"][:2]
    place = p.place_of_supply or (gstin[:2] if gstin else own)
    if p.invoice_date > today():
        raise bad_request("An invoice cannot be dated in the future.")
    tax = gst_split(p.taxable, service.rate if service.treatment == "FORWARD" else 0, place != own)
    total = money(p.taxable) + tax["cgst"] + tax["sgst"] + tax["igst"]
    year = p.invoice_date.year if p.invoice_date.month >= 4 else p.invoice_date.year - 1
    number = f"INV/{year}-{(year + 1) % 100:02d}/{await next_number(db, ctx.tenant_id, f'tax-invoice:{year}'):05d}"
    voucher = await propose(db, ctx, source="GST", kind="JOURNAL", fund_id=service.fund_id, when=p.invoice_date, reference=number,
                            narration=f"Tax invoice {number} to {p.recipient_name}: {p.description}",
                            lines=[entry(setup["receivableHeadId"], service.function_id, debit=total),
                                   entry(service.income_head_id, service.function_id, credit=p.taxable),
                                   entry(setup["cgstHeadId"], service.function_id, credit=tax["cgst"]),
                                   entry(setup["sgstHeadId"], service.function_id, credit=tax["sgst"]),
                                   entry(setup["igstHeadId"], service.function_id, credit=tax["igst"])])
    row = FinTaxInvoice(tenant_id=ctx.tenant_id, invoice_no=number, service_id=service.id, invoice_date=p.invoice_date,
                        recipient_name=p.recipient_name, recipient_gstin=gstin, place_of_supply=place, description=p.description,
                        treatment=service.treatment, sac=service.sac, rate=service.rate, taxable=money(p.taxable), total=total,
                        module_ref=p.module_ref, voucher_id=voucher.id, created_by=ctx.username, **tax)
    db.add(row)
    await db.flush()
    audit(db, ctx, "TAX_INVOICE", "tax_invoice", row.id, None, {"number": number, "total": float(total)})
    return row


@router.post("/gst/invoices", status_code=201)
async def create_invoice(payload: TaxInvoiceIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.manage")
    row = await raise_invoice(db, ctx, payload)
    await db.commit()
    return await invoice_detail(db, ctx, row)


@router.post("/gst/invoices/{invoice_id}/irn")
async def record_irn(invoice_id: str, payload: IrnIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.manage")
    row = await _one_invoice(db, ctx, invoice_id, lock=True)
    row.irn = payload.irn
    audit(db, ctx, "TAX_INVOICE_IRN", "tax_invoice", row.id, None, {"irn": payload.irn})
    await db.commit()
    return await invoice_detail(db, ctx, row)


@router.post("/gst/invoices/{invoice_id}/receipts", status_code=201)
async def record_receipt(invoice_id: str, payload: TaxReceiptIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.manage")
    setup = await _setup(db, ctx)
    row = await _one_invoice(db, ctx, invoice_id, lock=True)
    service = await db.scalar(select(FinGstService).where(FinGstService.id == row.service_id))
    receipts, vouchers = await _invoice_parts(db, [row])
    now = _invoice(row, service, receipts, vouchers)
    free = money(now["outstanding"]) - money(now["receiptWaiting"])
    if now["status"] != "ISSUED" or money(payload.amount) > free:
        raise bad_request(f"Only ₹{max(free, ZERO):,.2f} of this invoice is waiting to be received.")
    if payload.received_on < row.invoice_date or payload.received_on > today():
        raise bad_request("Money is received on or after the invoice date, up to today.")
    head = await head_of(db, ctx, payload.money_head_id, "the cash or bank account that received it", "ASSET")
    if head.kind not in CASH_KINDS:
        raise bad_request("Choose a cash or bank account.")
    voucher = await propose(db, ctx, source="GST", kind="RECEIPT", fund_id=service.fund_id, when=payload.received_on,
                            reference=payload.reference or row.invoice_no, narration=f"Received on tax invoice {row.invoice_no}",
                            lines=[entry(head.id, service.function_id, debit=payload.amount),
                                   entry(setup["receivableHeadId"], service.function_id, credit=payload.amount)])
    db.add(FinTaxReceipt(tenant_id=ctx.tenant_id, invoice_id=row.id, received_on=payload.received_on, amount=money(payload.amount),
                         voucher_id=voucher.id, created_by=ctx.username))
    await db.commit()
    return await invoice_detail(db, ctx, row)


# ------------------------------------------------------------------------------------------------
# Input tax credit
# ------------------------------------------------------------------------------------------------

async def _credits(db: AsyncSession, tenant_id: str):
    rows = (await db.execute(select(FinInputCredit).where(FinInputCredit.tenant_id == tenant_id))).scalars().all()
    return rows, await vouchers_by_id(db, [c.voucher_id for c in rows])


def _eligible(ctx: FinContext, claimed: List[str]):
    """Passed bills carrying GST from a registered supplier, not yet claimed."""
    standing = select(FinVoucher.id).where(FinVoucher.status == "POSTED", FinVoucher.reversed_by_id.is_(None))
    return (select(FinBill, FinVendor).join(FinVendor, FinVendor.id == FinBill.vendor_id)
            .where(FinBill.tenant_id == ctx.tenant_id, FinBill.status == "PASSED", FinBill.gst_amount > 0, FinVendor.gstin.isnot(None),
                   FinBill.voucher_id.in_(standing), FinBill.id.notin_(claimed or [""])))


async def _claimed(db: AsyncSession, ctx: FinContext) -> List[str]:
    rows, vouchers = await _credits(db, ctx.tenant_id)
    return [c.bill_id for c in rows if state_of(vouchers.get(c.voucher_id)) != "gone"]


@router.get("/gst/eligible-bills")
async def eligible_bills(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                         ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    stmt = _eligible(ctx, await _claimed(db, ctx))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinBill.bill_no.ilike(like), FinBill.invoice_no.ilike(like), FinVendor.name.ilike(like), FinVendor.gstin.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinBill.passed_at.desc()), skip, limit)
    return page([{"id": b.id, "billNo": b.bill_no, "vendorName": v.name, "gstin": v.gstin, "invoiceNo": b.invoice_no,
                  "invoiceDate": b.invoice_date, "gross": float(b.gross), "gst": float(b.gst_amount)} for b, v in rows], total, skip, limit)


async def claim_credit(db: AsyncSession, ctx: FinContext, bill_ids: List[str]) -> List[FinVoucher]:
    """Takes the GST of each bill out of what it was charged to and holds it as input credit, by a journal for approval."""
    setup = await _setup(db, ctx)
    ids = list(dict.fromkeys(bill_ids))
    found = (await db.execute(_eligible(ctx, await _claimed(db, ctx)).where(FinBill.id.in_(ids)))).all()
    if len(found) != len(ids):
        raise conflict("One of these bills can no longer be claimed. Refresh the list.")
    made = []
    for bill, vendor in found:
        interstate = vendor.gstin[:2] != setup["gstin"][:2]
        tax = money(bill.gst_amount)
        half = money(tax / 2)
        split = {"cgst": ZERO, "sgst": ZERO, "igst": tax} if interstate else {"cgst": half, "sgst": tax - half, "igst": ZERO}
        line = await db.scalar(select(FinBillLine).where(FinBillLine.bill_id == bill.id).order_by(FinBillLine.line_no).limit(1))
        voucher = await propose(db, ctx, source="GST", kind="JOURNAL", fund_id=bill.fund_id, when=today(), reference=bill.bill_no,
                                narration=f"Input tax credit on bill {bill.bill_no} of {vendor.name}",
                                lines=[entry(setup["creditHeadId"], line.function_id, debit=tax),
                                       entry(line.account_head_id, line.function_id, credit=tax)])
        db.add(FinInputCredit(tenant_id=ctx.tenant_id, bill_id=bill.id, claimed_on=today(), supplier_gstin=vendor.gstin,
                              invoice_no=bill.invoice_no, taxable=money(bill.gross - bill.gst_amount), voucher_id=voucher.id,
                              created_by=ctx.username, **split))
        made.append(voucher)
    audit(db, ctx, "INPUT_CREDIT", "gst", None, None, {"bills": len(made)})
    await db.flush()
    return made


@router.post("/gst/credits", status_code=201)
async def add_credits(payload: CreditIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.manage")
    made = await claim_credit(db, ctx, payload.bill_ids)
    await db.commit()
    return {"numbers": [v.draft_no for v in made]}


@router.get("/gst/credits")
async def list_credits(search: Optional[str] = Query(None), matched: Optional[bool] = Query(None), skip: int = Query(0, ge=0),
                       limit: int = Query(20, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    stmt = (select(FinInputCredit, FinBill.bill_no, FinVendor.name).join(FinBill, FinBill.id == FinInputCredit.bill_id)
            .join(FinVendor, FinVendor.id == FinBill.vendor_id).where(FinInputCredit.tenant_id == ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinBill.bill_no.ilike(like), FinVendor.name.ilike(like), FinInputCredit.supplier_gstin.ilike(like),
                              FinInputCredit.invoice_no.ilike(like)))
    if matched is not None:
        stmt = stmt.where(FinInputCredit.matched_on.isnot(None) if matched else FinInputCredit.matched_on.is_(None))
    rows, total = await paginate(db, stmt.order_by(FinInputCredit.claimed_on.desc(), FinBill.bill_no), skip, limit)
    vouchers = await vouchers_by_id(db, [c.voucher_id for c, _, _ in rows])
    return page([{"id": c.id, "billNo": bill, "vendorName": vendor, "gstin": c.supplier_gstin, "invoiceNo": c.invoice_no,
                  "claimedOn": c.claimed_on, "taxable": float(c.taxable), "tax": float(c.cgst + c.sgst + c.igst),
                  "state": state_of(vouchers.get(c.voucher_id)), "voucher": voucher_ref(vouchers.get(c.voucher_id)),
                  "matchedOn": c.matched_on} for c, bill, vendor in rows], total, skip, limit)


@router.post("/gst/credits/match")
async def match_credits(payload: CreditMatchIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Checks claimed credit against the supplier return statement downloaded from the portal."""
    ctx.require("gst.manage")
    try:
        rows = read_csv(payload.csv, ["gstin", "invoiceno", "taxable", "tax"])
    except ValueError as exc:
        raise bad_request(str(exc))
    credits, vouchers = await _credits(db, ctx.tenant_id)
    open_ones = {(c.supplier_gstin.upper(), c.invoice_no.strip().lower()): c for c in credits
                 if c.matched_on is None and state_of(vouchers.get(c.voucher_id)) != "gone"}
    matched, unmatched = 0, []
    for number, r in enumerate(rows, start=2):
        try:
            tax = money(r["tax"].replace(",", ""))
        except (ValueError, ArithmeticError):
            raise bad_request(f"Row {number}: the amounts must be numbers.")
        key = (r["gstin"].upper(), r["invoiceno"].strip().lower())
        credit = open_ones.get(key)
        if credit is None:
            unmatched.append({"gstin": key[0], "invoiceNo": r["invoiceno"], "tax": float(tax), "why": "No claim for this invoice"})
        elif abs(tax - (credit.cgst + credit.sgst + credit.igst)) > Decimal("1"):
            unmatched.append({"gstin": key[0], "invoiceNo": r["invoiceno"], "tax": float(tax),
                              "why": f"Claimed ₹{credit.cgst + credit.sgst + credit.igst:,.2f}"})
        else:
            credit.matched_on = today()
            open_ones.pop(key)
            matched += 1
    audit(db, ctx, "INPUT_CREDIT_MATCHED", "gst", None, None, {"matched": matched, "unmatched": len(unmatched)})
    await db.commit()
    return {"matched": matched, "unmatched": unmatched[:50], "unmatchedCount": len(unmatched), "claimsNotInStatement": len(open_ones)}


# ------------------------------------------------------------------------------------------------
# Returns and payment
# ------------------------------------------------------------------------------------------------

async def month_figures(db: AsyncSession, ctx: FinContext, month: str) -> Dict:
    first, last = _month_bounds(month)
    rows = (await db.execute(select(FinTaxInvoice, FinGstService).join(FinGstService, FinGstService.id == FinTaxInvoice.service_id)
                             .where(FinTaxInvoice.tenant_id == ctx.tenant_id, FinTaxInvoice.invoice_date >= first,
                                    FinTaxInvoice.invoice_date <= last).order_by(FinTaxInvoice.invoice_no))).all()
    _, vouchers = await _invoice_parts(db, [x for x, _ in rows])
    issued = [x for x, _ in rows if state_of(vouchers.get(x.voucher_id)) == "posted"]
    waiting = sum(1 for x, _ in rows if state_of(vouchers.get(x.voucher_id)) == "waiting")
    credits, seen = await _credits(db, ctx.tenant_id)
    claimed = [c for c in credits if first <= c.claimed_on <= last and state_of(seen.get(c.voucher_id)) == "posted"]

    def total(items, key):
        return sum((getattr(x, key) for x in items), ZERO)

    forward = [x for x in issued if x.treatment == "FORWARD"]
    output = {"IGST": total(forward, "igst"), "CGST": total(forward, "cgst"), "SGST": total(forward, "sgst")}
    credit = {"IGST": total(claimed, "igst"), "CGST": total(claimed, "cgst"), "SGST": total(claimed, "sgst")}
    # credit not used earlier is carried: everything claimed up to the month's end, less what other returns have already set off
    spent = await _credit_used(db, ctx, month)
    to_date = [c for c in credits if c.claimed_on <= last and state_of(seen.get(c.voucher_id)) == "posted"]
    available = {t: max(ZERO, total(to_date, t.lower()) - spent[t]) for t in TAXES}
    result = set_off(output, available)
    setup = await get_setting(db, ctx.tenant_id, "gst.setup") or {}
    books = {}
    for tax in TAXES:
        head = setup.get(f"{tax.lower()}HeadId")
        # tax raised by invoices in the month as the ledger shows it, to prove the return comes from the books
        value = await db.scalar(select(func.coalesce(func.sum(FinVoucherLine.credit - FinVoucherLine.debit), 0))
                                .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                                .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == (head or ""),
                                       FinVoucher.status == "POSTED", FinVoucher.source_module == "GST", FinVoucher.reversed_by_id.is_(None),
                                       FinVoucher.voucher_date >= first, FinVoucher.voucher_date <= last,
                                       FinVoucher.id.notin_(select(FinGstFiling.voucher_id).where(FinGstFiling.voucher_id.isnot(None)))))
        books[tax] = money(value or 0)
    return {"month": month, "invoices": issued, "waiting": waiting,
            "outward": {"taxable": total(forward, "taxable"), "exempt": total([x for x in issued if x.treatment == "EXEMPT"], "taxable"),
                        "reverse": total([x for x in issued if x.treatment == "REVERSE"], "taxable")},
            "output": output, "credit": credit, "broughtForward": {t: max(ZERO, available[t] - credit[t]) for t in TAXES},
            "used": result["used"], "payable": result["payable"], "carried": result["carried"],
            "books": books, "agrees": all(books[t] == output[t] for t in TAXES)}


async def _credit_used(db: AsyncSession, ctx: FinContext, month: str) -> Dict[str, Decimal]:
    """Input credit, by tax, that the standing returns of other months have set off. A later month's return counts too."""
    rows = (await db.execute(select(FinGstFiling).where(FinGstFiling.tenant_id == ctx.tenant_id, FinGstFiling.month != month))).scalars().all()
    vouchers = await vouchers_by_id(db, [f.voucher_id for f in rows])
    spent = {t: ZERO for t in TAXES}
    for f in rows:
        if state_of(vouchers.get(f.voucher_id)) != "gone":
            for source, targets in loads(f.figures_json, {}).get("used", {}).items():
                spent[source] += sum((money(str(v)) for v in targets.values()), ZERO)
    return spent


def _numbers(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_numbers(v) for v in value]
    return value


async def _filing(db: AsyncSession, ctx: FinContext, month: str) -> Optional[Dict]:
    rows = (await db.execute(select(FinGstFiling).where(FinGstFiling.tenant_id == ctx.tenant_id, FinGstFiling.month == month)
                             .order_by(FinGstFiling.created_at.desc()))).scalars().all()
    vouchers = await vouchers_by_id(db, [f.voucher_id for f in rows])
    live = next((f for f in rows if state_of(vouchers.get(f.voucher_id)) != "gone"), None)
    if live is None:
        return None
    dues = (await db.execute(select(FinGstDue).where(FinGstDue.filing_id == live.id))).scalars().all()
    paid = (await db.execute(select(FinPaymentItem.ref_id, FinPaymentItem.status, FinPaymentItem.utr).where(
        FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "GSTTAX", FinPaymentItem.ref_id.in_([d.id for d in dues] or [""]),
        FinPaymentItem.status.in_(("PENDING", "PAID"))))).all()
    status = {r: (s, u) for r, s, u in paid}
    return {"acknowledgement": live.acknowledgement, "filedBy": live.created_by, "filedAt": live.created_at,
            "voucher": voucher_ref(vouchers.get(live.voucher_id)),
            "dues": [{"tax": d.tax, "amount": float(d.amount), "status": status.get(d.id, (None, None))[0], "utr": status.get(d.id, (None, None))[1]}
                     for d in dues]}


@router.get("/gst/summary")
async def summary(month: str = Query(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"), ctx: FinContext = Depends(fin_context),
                  db: AsyncSession = Depends(get_read_db)):
    """The month's summary return (the figures of GSTR-3B), proved against the ledger, with whether it is filed and paid."""
    ctx.require("gst.view")
    figures = await month_figures(db, ctx, month)
    figures["invoiceCount"] = len(figures.pop("invoices"))
    _, last = _month_bounds(month)
    filing = await _filing(db, ctx, month)
    return {**_numbers(figures), "filing": filing,
            "canFile": ctx.can("gst.file") and filing is None and last < today() and figures["waiting"] == 0 and figures["agrees"]}


async def file_month(db: AsyncSession, ctx: FinContext, month: str, acknowledgement: str) -> FinGstFiling:
    """Records the summary return as filed on the portal: input credit is set off by a journal and what is left becomes payable."""
    setup = await _setup(db, ctx)
    first, last = _month_bounds(month)
    if last >= today():
        raise bad_request("A return is filed after the month ends.")
    if await _filing(db, ctx, month):
        raise conflict("This month is already recorded as filed.")
    figures = await month_figures(db, ctx, month)
    if figures["waiting"]:
        raise conflict(f"{figures['waiting']} invoice(s) of the month are waiting for approval.")
    if not figures["agrees"]:
        raise conflict("The tax in the invoices does not agree with the ledger for the month.")
    fund_id = await db.scalar(select(FinGstService.fund_id).where(FinGstService.tenant_id == ctx.tenant_id).order_by(FinGstService.code).limit(1))
    function_id = await db.scalar(select(FinGstService.function_id).where(FinGstService.tenant_id == ctx.tenant_id)
                                  .order_by(FinGstService.code).limit(1))
    heads = {t: setup[f"{t.lower()}HeadId"] for t in TAXES}
    lines = []
    for targets in figures["used"].values():
        for target, amount in targets.items():
            lines += [entry(heads[target], function_id, debit=amount), entry(setup["creditHeadId"], function_id, credit=amount)]
    voucher = None
    if lines:
        voucher = await propose(db, ctx, source="GST", kind="JOURNAL", fund_id=fund_id, when=today(), reference=acknowledgement,
                                narration=f"GST input credit set off in the return for {month_name(month)}", lines=lines)
    snapshot = {k: v for k, v in figures.items() if k != "invoices"}
    row = FinGstFiling(tenant_id=ctx.tenant_id, month=month, acknowledgement=acknowledgement, figures_json=dumps(_numbers(snapshot)),
                       voucher_id=voucher.id if voucher else None, created_by=ctx.username)
    db.add(row)
    await db.flush()
    for tax, amount in figures["payable"].items():
        if amount > 0:
            db.add(FinGstDue(tenant_id=ctx.tenant_id, filing_id=row.id, tax=tax, head_id=heads[tax], fund_id=fund_id, function_id=function_id,
                             amount=amount))
    audit(db, ctx, "GST_FILED", "gst_filing", row.id, None, {"month": month, "acknowledgement": acknowledgement})
    await db.flush()
    return row


@router.post("/gst/filings", status_code=201)
async def add_filing(payload: FilingIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.file")
    await file_month(db, ctx, payload.month, payload.acknowledgement)
    await db.commit()
    return await summary(payload.month, ctx, db)


@router.get("/gst/returns/{kind}/export")
async def export_return(kind: str, month: Optional[str] = Query(None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
                        year: Optional[int] = Query(None, ge=2000, le=2100), ctx: FinContext = Depends(fin_context),
                        db: AsyncSession = Depends(get_read_db)):
    """The figures for the outward supplies, summary, deduction (TDS) and annual returns, as files."""
    ctx.require("gst.view")
    setup = await get_setting(db, ctx.tenant_id, "gst.setup") or {}
    head = [f"GSTIN {setup.get('gstin', 'not set up')}", "Figures only: file them on the GST portal; no connection is built."]
    if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE":
        head.insert(0, "SAMPLE CHART - not the city's official books")
    if kind == "annual":
        if not year:
            raise bad_request("Give the year the financial year starts in.")
        body = []
        for offset in range(12):
            number = 4 + offset
            m = f"{year + (number - 1) // 12}-{(number - 1) % 12 + 1:02d}"
            f = await month_figures(db, ctx, m)
            body.append([m, f"{f['outward']['taxable']:.2f}", f"{f['outward']['exempt']:.2f}", f"{f['outward']['reverse']:.2f}"]
                        + [f"{f['output'][t]:.2f}" for t in TAXES] + [f"{f['credit'][t]:.2f}" for t in TAXES])
        return csv_response(f"gst-annual-{year}.csv", ["month", "taxable", "exempt", "reverseCharge", "igst", "cgst", "sgst", "itcIgst",
                                                        "itcCgst", "itcSgst"], body, head + [f"Annual figures {year}-{(year + 1) % 100:02d}"])
    if not month:
        raise bad_request("Choose the month.")
    if kind == "outward":
        f = await month_figures(db, ctx, month)
        body = [[x.invoice_no, x.invoice_date, x.recipient_name, x.recipient_gstin or "", x.place_of_supply, x.sac, x.treatment, f"{x.rate}",
                 f"{x.taxable:.2f}", f"{x.cgst:.2f}", f"{x.sgst:.2f}", f"{x.igst:.2f}", f"{x.total:.2f}"] for x in f["invoices"]]
        return csv_response(f"gstr1-{month}.csv", ["invoice", "date", "recipient", "gstin", "place", "sac", "treatment", "rate", "taxable",
                                                   "cgst", "sgst", "igst", "total"], body, head + [f"Outward supplies, {month}"])
    if kind == "summary":
        f = await month_figures(db, ctx, month)
        body = [["Taxable supplies", f"{f['outward']['taxable']:.2f}", "", ""], ["Exempt supplies", f"{f['outward']['exempt']:.2f}", "", ""],
                ["Reverse charge supplies", f"{f['outward']['reverse']:.2f}", "", ""]]
        body += [["Tax on supplies", f"{f['output']['IGST']:.2f}", f"{f['output']['CGST']:.2f}", f"{f['output']['SGST']:.2f}"],
                 ["Input credit of the month", f"{f['credit']['IGST']:.2f}", f"{f['credit']['CGST']:.2f}", f"{f['credit']['SGST']:.2f}"],
                 ["Input credit brought forward"] + [f"{f['broughtForward'][t]:.2f}" for t in TAXES],
                 ["Input credit carried forward"] + [f"{f['carried'][t]:.2f}" for t in TAXES],
                 ["Payable in cash", f"{f['payable']['IGST']:.2f}", f"{f['payable']['CGST']:.2f}", f"{f['payable']['SGST']:.2f}"]]
        return csv_response(f"gstr3b-{month}.csv", ["particulars", "valueOrIgst", "cgst", "sgst"], body, head + [f"Summary return, {month}"])
    if kind == "tds":
        rows = await tds_rows(db, ctx, month, None)
        body = [[r["gstin"], r["vendorName"], f"{r['base']:.2f}", f"{r['cgst']:.2f}", f"{r['sgst']:.2f}", f"{r['igst']:.2f}",
                 f"{r['tax']:.2f}", f"{r['remitted']:.2f}", r["certificate"] or ""] for r in rows]
        return csv_response(f"gstr7-{month}.csv", ["gstin", "supplier", "paidAmount", "cgst", "sgst", "igst", "total", "remitted", "certificate"],
                            body, head + [f"Tax deducted at source, {month}"])
    raise not_found("There is no such return.")


# ------------------------------------------------------------------------------------------------
# Paying the tax
# ------------------------------------------------------------------------------------------------

async def _gst_waiting(db, ctx, search, ids, skip, limit):
    gone = select(FinVoucher.id).where(or_(FinVoucher.status == "DISCARDED", FinVoucher.reversed_by_id.isnot(None)))
    not_in = select(FinVoucher.id).where(FinVoucher.status.in_(("DRAFT", "SUBMITTED", "REJECTED")))
    stmt = (select(FinGstDue, FinGstFiling, FinFund).join(FinGstFiling, FinGstFiling.id == FinGstDue.filing_id)
            .join(FinFund, FinFund.id == FinGstDue.fund_id)
            .where(FinGstDue.tenant_id == ctx.tenant_id,
                   or_(FinGstFiling.voucher_id.is_(None), FinGstFiling.voucher_id.notin_(gone)),
                   or_(FinGstFiling.voucher_id.is_(None), FinGstFiling.voucher_id.notin_(not_in)),
                   FinGstDue.id.notin_(_taken(ctx, "GSTTAX"))))
    if ids is not None:
        stmt = stmt.where(FinGstDue.id.in_(ids))
    if _like(search):
        stmt = stmt.where(or_(FinGstDue.tax.ilike(_like(search)), FinGstFiling.month.ilike(_like(search))))
    rows, total = await paginate(db, stmt.order_by(FinGstFiling.month, FinGstDue.tax), skip, limit)
    return [{"kind": "GSTTAX", "refId": d.id, "reference": f"{d.tax} {f.month}", "payee": "GST electronic cash ledger",
             "detail": f"{d.tax} payable in the return for {month_name(f.month)}", "amount": float(d.amount), "date": f.created_at.date(), "fund": fund,
             "headId": d.head_id, "functionId": d.function_id, "vendor": None, "named": True, "challan": True} for d, f, fund in rows], total


async def _gst_still(db, ctx, item) -> Optional[str]:
    filing = await db.scalar(select(FinGstFiling).join(FinGstDue, FinGstDue.filing_id == FinGstFiling.id).where(FinGstDue.id == item.ref_id))
    voucher = (await vouchers_by_id(db, [filing.voucher_id])).get(filing.voucher_id)
    return None if state_of(voucher) == "posted" else f"{item.reference}: the return's set-off is no longer in the books."


WAITING["GSTTAX"] = _gst_waiting
STILL_PAYABLE["GSTTAX"] = _gst_still


# ------------------------------------------------------------------------------------------------
# GST deducted from suppliers
# ------------------------------------------------------------------------------------------------

async def tds_rows(db: AsyncSession, ctx: FinContext, month: str, search: Optional[str]) -> List[Dict]:
    """Supplier by supplier, the GST deducted from bills passed in the month and how much of it has been remitted."""
    first, last = _month_bounds(month)
    start = datetime.datetime.combine(first, datetime.time()) - datetime.timedelta(minutes=330)
    end = datetime.datetime.combine(last + datetime.timedelta(days=1), datetime.time()) - datetime.timedelta(minutes=330)
    found = (await db.execute(
        select(FinBillDeduction, FinBill, FinVendor).join(FinBill, FinBill.id == FinBillDeduction.bill_id)
        .join(FinVendor, FinVendor.id == FinBill.vendor_id)
        .where(FinBillDeduction.tenant_id == ctx.tenant_id, FinBillDeduction.category == "GST_TDS", FinBillDeduction.amount > 0,
               FinBill.status == "PASSED", FinBill.passed_at >= start, FinBill.passed_at < end).order_by(FinVendor.name, FinBill.bill_no))).all()
    paid = dict((await db.execute(
        select(FinPaymentItem.ref_id, FinPaymentItem.utr).join(FinPayment, FinPayment.id == FinPaymentItem.payment_id)
        .where(FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "DEDUCTION", FinPaymentItem.status == "PAID",
               FinPaymentItem.ref_id.in_([d.id for d, _, _ in found] or [""])))).all())
    own = (await get_setting(db, ctx.tenant_id, "gst.setup") or {}).get("gstin", "")[:2]
    certificates = {c.vendor_id: c.number for c in (await db.execute(select(FinTdsCertificate).where(
        FinTdsCertificate.tenant_id == ctx.tenant_id, FinTdsCertificate.month == month))).scalars().all()}
    rows: Dict[str, Dict] = {}
    for d, bill, vendor in found:
        r = rows.setdefault(vendor.id, {"vendorId": vendor.id, "vendorName": vendor.name, "gstin": vendor.gstin or "", "base": ZERO,
                                        "cgst": ZERO, "sgst": ZERO, "igst": ZERO, "tax": ZERO, "remitted": ZERO, "bills": [],
                                        "certificate": certificates.get(vendor.id)})
        r["base"] += d.base
        r["tax"] += d.amount
        if own and vendor.gstin and vendor.gstin[:2] != own:
            r["igst"] += d.amount
        else:
            half = money(d.amount / 2)
            r["cgst"] += half
            r["sgst"] += d.amount - half
        if d.id in paid:
            r["remitted"] += d.amount
        r["bills"].append({"billNo": bill.bill_no, "invoiceNo": bill.invoice_no, "base": d.base, "tax": d.amount, "challan": paid.get(d.id)})
    out = list(rows.values())
    if search and search.strip():
        wanted = search.strip().lower()
        out = [r for r in out if wanted in r["vendorName"].lower() or wanted in r["gstin"].lower()]
    return out


@router.get("/gst/tds")
async def list_tds(month: str = Query(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"), search: Optional[str] = Query(None),
                   skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                   ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    rows = await tds_rows(db, ctx, month, search)
    _, last = _month_bounds(month)
    items = [{**r, "bills": len(r["bills"]),
              "canCertify": ctx.can("gst.file") and not r["certificate"] and r["remitted"] == r["tax"] and last < today()}
             for r in rows[skip:skip + limit]]
    return page(_numbers(items), len(rows), skip, limit)


async def certify(db: AsyncSession, ctx: FinContext, month: str, vendor_id: str) -> FinTdsCertificate:
    _, last = _month_bounds(month)
    if last >= today():
        raise bad_request("A certificate is issued after the month ends.")
    row = next((r for r in await tds_rows(db, ctx, month, None) if r["vendorId"] == vendor_id), None)
    if row is None:
        raise bad_request("No GST was deducted from this supplier in that month.")
    if row["certificate"]:
        raise conflict(f"Certificate {row['certificate']} is already issued.")
    if row["remitted"] != row["tax"]:
        raise conflict("All of the tax deducted has to be remitted before it is certified.")
    certificate = FinTdsCertificate(tenant_id=ctx.tenant_id, number=f"GTC/{month}/{await next_number(db, ctx.tenant_id, 'tds-certificate'):04d}",
                                    month=month, vendor_id=vendor_id, snapshot_json=dumps(_numbers(row)), issued_by=ctx.username)
    db.add(certificate)
    audit(db, ctx, "GST_TDS_CERTIFICATE", "gst", None, None, {"number": certificate.number})
    await db.flush()
    return certificate


@router.post("/gst/tds/certificates", status_code=201)
async def issue_certificate(payload: CertificateIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("gst.file")
    certificate = await certify(db, ctx, payload.month, payload.vendor_id)
    await db.commit()
    return {"id": certificate.id, "number": certificate.number}


@router.get("/gst/tds/certificates/export")
async def export_certificate(month: str = Query(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"), vendor_id: str = Query(..., alias="vendorId"),
                             ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("gst.view")
    c = await db.scalar(select(FinTdsCertificate).where(FinTdsCertificate.tenant_id == ctx.tenant_id, FinTdsCertificate.month == month,
                                                        FinTdsCertificate.vendor_id == vendor_id))
    if c is None:
        raise not_found("No certificate has been issued for this supplier and month.")
    f = loads(c.snapshot_json, {})
    setup = await get_setting(db, ctx.tenant_id, "gst.setup") or {}
    notes = [f"GST deducted at source: certificate {c.number} for {c.month}", f"Deductor {setup.get('legalName', '')} GSTIN {setup.get('gstin', '')}",
             f"Supplier {f['vendorName']} GSTIN {f['gstin']}", f"Issued by {c.issued_by}; the signed portal certificate (GSTR-7A) is not generated here."]
    body = [[b["billNo"], b["invoiceNo"], f"{b['base']:.2f}", f"{b['tax']:.2f}", b["challan"] or ""] for b in f["bills"]]
    body.append(["TOTAL", "", f"{f['base']:.2f}", f"{f['tax']:.2f}", ""])
    return csv_response(f"gst-tds-{c.month}.csv", ["bill", "invoice", "paidAmount", "taxDeducted", "challan"], body, notes)


# ------------------------------------------------------------------------------------------------
# Keeping the tax figures honest when vouchers are reversed
# ------------------------------------------------------------------------------------------------

async def _reversal_guard(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> Optional[str]:
    invoice = await db.scalar(select(FinTaxInvoice).where(FinTaxInvoice.tenant_id == ctx.tenant_id, FinTaxInvoice.voucher_id == voucher.id))
    if invoice:
        receipts, vouchers = await _invoice_parts(db, [invoice])
        if any(state_of(vouchers.get(r.voucher_id)) != "gone" for r in receipts):
            return f"Money has been received on {invoice.invoice_no}. Reverse that first."
        month = invoice.invoice_date.strftime("%Y-%m")
        if await _filing(db, ctx, month):
            return f"The return for {month_name(month)} is filed with {invoice.invoice_no} in it. It is corrected by a credit note, which is not built."
    filing = await db.scalar(select(FinGstFiling).where(FinGstFiling.tenant_id == ctx.tenant_id, FinGstFiling.voucher_id == voucher.id))
    if filing and await db.scalar(select(FinPaymentItem.id).where(
            FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind == "GSTTAX", FinPaymentItem.status.in_(("PENDING", "PAID")),
            FinPaymentItem.ref_id.in_(select(FinGstDue.id).where(FinGstDue.filing_id == filing.id))).limit(1)):
        return "Tax of this return is paid or on a payment order. Undo that first."
    return None


REVERSAL_GUARDS.append(_reversal_guard)

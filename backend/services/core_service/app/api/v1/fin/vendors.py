"""
The one payee master (FIN-F03): suppliers, contractors, advocates, utilities and staff, shared by every module that raises a
bill. A payee is paid only after someone other than the person who entered the details has verified them.
"""
import re
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import PAN_PATTERN, gstin_problem
from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, utcnow
from app.db.fin_models import FinDeductionRule, FinVendor
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import BlockIn, VendorIn
from .common import FinContext, audit, fin_context, next_number

router = APIRouter()

IFSC_PATTERN = r"^[A-Z]{4}0[A-Z0-9]{6}$"
KINDS = {"SUPPLIER": "Supplier", "CONTRACTOR": "Contractor", "ADVOCATE": "Advocate", "UTILITY": "Utility", "EMPLOYEE": "Employee",
         "OTHER": "Other payee"}


def mask(number: Optional[str]) -> Optional[str]:
    if not number:
        return None
    return f"····{number[-4:]}" if len(number) > 4 else number


def vendor_dict(v: FinVendor, full: bool = False) -> Dict:
    return {"id": v.id, "vendorNo": v.vendor_no, "kind": v.kind, "kindName": KINDS[v.kind], "name": v.name, "pan": v.pan, "gstin": v.gstin,
            "address": v.address, "mobile": v.mobile, "email": v.email, "bankName": v.bank_name,
            "accountNumber": v.account_number if full else mask(v.account_number), "ifsc": v.ifsc, "tdsRuleId": v.tds_rule_id,
            "gstTds": v.gst_tds, "status": v.status, "statusReason": v.status_reason, "changedBy": v.changed_by, "verifiedBy": v.verified_by,
            "verifiedAt": v.verified_at, "hasBank": bool(v.account_number and v.ifsc)}


async def load_vendor(db: AsyncSession, ctx: FinContext, vendor_id: str, lock: bool = False) -> FinVendor:
    stmt = select(FinVendor).where(FinVendor.tenant_id == ctx.tenant_id, FinVendor.id == vendor_id)
    if lock:
        stmt = stmt.with_for_update()
    vendor = await db.scalar(stmt)
    if vendor is None:
        raise not_found("This payee was not found.")
    return vendor


async def active_vendor(db: AsyncSession, ctx: FinContext, vendor_id: str) -> FinVendor:
    vendor = await load_vendor(db, ctx, vendor_id)
    if vendor.status != "ACTIVE":
        raise bad_request(f"{vendor.name} is {'blocked' if vendor.status == 'BLOCKED' else 'waiting to be verified'}. "
                          "Only a verified payee can be used here.")
    return vendor


async def _checked(db: AsyncSession, ctx: FinContext, payload: VendorIn, vendor_id: Optional[str]) -> Dict:
    data = payload.model_dump()
    for key in ("pan", "gstin", "ifsc"):
        data[key] = (data[key] or "").upper() or None
    for key in ("address", "mobile", "email", "bank_name", "account_number", "tds_rule_id"):
        data[key] = data[key] or None
    pan, gstin = data["pan"], data["gstin"]
    if pan and not re.match(PAN_PATTERN, pan):
        raise bad_request("That is not the shape of a PAN (for example ABCPE1234F).")
    if gstin:
        problem = gstin_problem(gstin, pan)
        if problem:
            raise bad_request(problem)
    bank = (data["bank_name"], data["account_number"], data["ifsc"])
    if any(bank) and not all(bank):
        raise bad_request("Give the bank name, account number and IFSC together.")
    if data["ifsc"] and not re.match(IFSC_PATTERN, data["ifsc"]):
        raise bad_request("That is not the shape of an IFSC (for example SBIN0001234).")
    if data["tds_rule_id"]:
        rule = await db.scalar(select(FinDeductionRule).where(FinDeductionRule.tenant_id == ctx.tenant_id,
                                                              FinDeductionRule.id == data["tds_rule_id"]))
        if rule is None or rule.category != "INCOME_TAX" or not rule.is_active:
            raise bad_request("Choose an income-tax deduction that is in use.")
        if not pan:
            raise bad_request("A PAN is needed to deduct income tax.")
    if data["gst_tds"] and not gstin:
        raise bad_request("A GSTIN is needed to deduct GST TDS.")
    if pan:
        stmt = select(FinVendor).where(FinVendor.tenant_id == ctx.tenant_id, FinVendor.pan == pan)
        if vendor_id:
            stmt = stmt.where(FinVendor.id != vendor_id)
        other = await db.scalar(stmt.limit(1))
        if other:
            raise conflict(f"PAN {pan} already belongs to {other.name} ({other.vendor_no}). One payee has one record.")
    return data


@router.get("/vendors")
async def list_vendors(search: Optional[str] = Query(None), status: Optional[str] = Query(None), kind: Optional[str] = Query(None),
                       skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("vendors.view")
    stmt = select(FinVendor).where(FinVendor.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinVendor.name.ilike(like), FinVendor.vendor_no.ilike(like), FinVendor.pan.ilike(like),
                              FinVendor.gstin.ilike(like), FinVendor.mobile.ilike(like)))
    if status:
        stmt = stmt.where(FinVendor.status == status)
    if kind:
        stmt = stmt.where(FinVendor.kind == kind)
    rows, total = await paginate(db, stmt.order_by(func.lower(FinVendor.name)), skip, limit)
    return page([vendor_dict(r[0]) for r in rows], total, skip, limit)


async def _detail(db: AsyncSession, ctx: FinContext, vendor: FinVendor) -> Dict:
    rule = None
    if vendor.tds_rule_id:
        rule = await db.scalar(select(FinDeductionRule).where(FinDeductionRule.id == vendor.tds_rule_id))
    full = ctx.can("vendors.manage") or ctx.can("vendors.verify")
    return {**vendor_dict(vendor, full), "tdsRuleName": rule.name if rule else None,
            "can": {"edit": ctx.can("vendors.manage"),
                    "verify": vendor.status == "PENDING" and ctx.can("vendors.verify") and vendor.changed_by != ctx.username,
                    "block": ctx.can("vendors.verify")},
            "verifyBlocker": "You entered these details, so someone else must verify them."
            if vendor.status == "PENDING" and ctx.can("vendors.verify") and vendor.changed_by == ctx.username else None}


@router.get("/vendors/{vendor_id}")
async def get_vendor(vendor_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("vendors.view")
    return await _detail(db, ctx, await load_vendor(db, ctx, vendor_id))


@router.post("/vendors", status_code=201)
async def create_vendor(payload: VendorIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("vendors.manage")
    data = await _checked(db, ctx, payload, None)
    vendor = FinVendor(tenant_id=ctx.tenant_id, vendor_no=f"V-{await next_number(db, ctx.tenant_id, 'vendor'):05d}",
                       changed_by=ctx.username, **data)
    db.add(vendor)
    await db.flush()
    audit(db, ctx, "VENDOR_ADDED", "vendor", vendor.id, None, {"vendorNo": vendor.vendor_no, "name": vendor.name})
    await db.commit()
    return await _detail(db, ctx, vendor)


@router.put("/vendors/{vendor_id}")
async def change_vendor(vendor_id: str, payload: VendorIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Any change sends the payee back to be verified: a changed bank account is the usual way money is diverted."""
    ctx.require("vendors.manage")
    vendor = await load_vendor(db, ctx, vendor_id, lock=True)
    data = await _checked(db, ctx, payload, vendor.id)
    old = vendor_dict(vendor)
    changed = [k for k, v in data.items() if getattr(vendor, k) != v]
    if not changed:
        return await _detail(db, ctx, vendor)
    for key, value in data.items():
        setattr(vendor, key, value)
    vendor.changed_by, vendor.verified_by, vendor.verified_at = ctx.username, None, None
    if vendor.status != "BLOCKED":
        vendor.status = "PENDING"
    audit(db, ctx, "VENDOR_CHANGED", "vendor", vendor.id, old, {**vendor_dict(vendor), "changed": changed})
    await db.commit()
    return await _detail(db, ctx, vendor)


@router.post("/vendors/{vendor_id}/verify")
async def verify_vendor(vendor_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("vendors.verify")
    vendor = await load_vendor(db, ctx, vendor_id, lock=True)
    if vendor.status != "PENDING":
        raise conflict("This payee is not waiting to be verified.")
    if vendor.changed_by == ctx.username:
        raise forbidden("You entered these details, so someone else must verify them.")
    vendor.status, vendor.verified_by, vendor.verified_at, vendor.status_reason = "ACTIVE", ctx.username, utcnow(), None
    audit(db, ctx, "VENDOR_VERIFIED", "vendor", vendor.id)
    await db.commit()
    return await _detail(db, ctx, vendor)


@router.post("/vendors/{vendor_id}/block")
async def block_vendor(vendor_id: str, payload: BlockIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("vendors.verify")
    vendor = await load_vendor(db, ctx, vendor_id, lock=True)
    if payload.blocked == (vendor.status == "BLOCKED"):
        raise conflict("This payee is already in that state.")
    # an unblocked payee is verified again before the next payment
    vendor.status, vendor.status_reason = ("BLOCKED" if payload.blocked else "PENDING"), payload.reason
    if not payload.blocked:
        vendor.changed_by, vendor.verified_by, vendor.verified_at = ctx.username, None, None
    audit(db, ctx, "VENDOR_BLOCKED" if payload.blocked else "VENDOR_UNBLOCKED", "vendor", vendor.id, None, {"reason": payload.reason})
    await db.commit()
    return await _detail(db, ctx, vendor)

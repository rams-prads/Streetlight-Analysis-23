"""Chart of accounts, funds, functions, financial years and accounting months (FIN-F01, F02; month lock for F23)."""
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS, HEAD_TYPES, months_of_year
from app.core.module_kit import bad_request, conflict, not_found, page, paginate, today, utcnow
from app.db.fin_models import (
    FinAccountHead, FinFunction, FinFund, FinHeadMap, FinPeriod, FinVoucher, FinVoucherLine, FinYear, FinYearClose,
)
from app.db.fin_office_models import FinFunctionary
from app.db.models import Ward
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import CodeNameCreate, CodeNameUpdate, HeadCreate, HeadImport, HeadUpdate, ReasonBody, YearCreate
from .common import FinContext, PERMISSIONS, audit, csv_response, fin_context, get_setting, read_csv, set_setting

router = APIRouter()

HEAD_KINDS = CASH_KINDS + ("RECEIVABLE", "PAYABLE", "DEPOSIT", "DEPOSIT_CLEARING", "ADVANCE", "ADVANCE_GIVEN", "SUSPENSE", "MUNICIPAL_FUND", "")


@router.get("/access")
async def access(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """What this person may do in Finance, and whether the books are set up yet."""
    heads = await db.scalar(select(func.count(FinAccountHead.id)).where(FinAccountHead.tenant_id == ctx.tenant_id)) or 0
    return {"permissions": sorted(k for k in PERMISSIONS if ctx.can(k)), "username": ctx.username, "tenantId": ctx.tenant_id,
            "chartSource": await get_setting(db, ctx.tenant_id, "chart.source"), "hasChart": heads > 0}


# ------------------------------------------------------------------------------------------------
# Account heads
# ------------------------------------------------------------------------------------------------

def head_dict(h: FinAccountHead) -> Dict:
    return {"id": h.id, "code": h.code, "name": h.name, "headType": h.head_type, "parentCode": h.parent_code, "isPosting": h.is_posting,
            "kind": h.kind, "isActive": h.is_active}


def _head_query(ctx: FinContext, search: Optional[str], head_type: Optional[str], posting_only: bool, active_only: bool, cash_only: bool):
    stmt = select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinAccountHead.code.ilike(like), FinAccountHead.name.ilike(like)))
    if head_type:
        stmt = stmt.where(FinAccountHead.head_type == head_type)
    if posting_only:
        stmt = stmt.where(FinAccountHead.is_posting.is_(True))
    if active_only:
        stmt = stmt.where(FinAccountHead.is_active.is_(True))
    if cash_only:
        stmt = stmt.where(FinAccountHead.kind.in_(CASH_KINDS))
    return stmt.order_by(FinAccountHead.code)


def module_balance_heads(tenant_id: str):
    """Accounts that carry a module's balances. Only that module's postings belong in them, or the control check differs."""
    held = select(FinAccountHead.id).where(FinAccountHead.tenant_id == tenant_id, FinAccountHead.kind == "DEPOSIT")
    return select(FinHeadMap.account_head_id).where(FinHeadMap.tenant_id == tenant_id, or_(FinHeadMap.source_code.like("BUCKET:%"), FinHeadMap.account_head_id.in_(held)))


def spendable_heads():
    """What a bill, order or budget line can be charged to: an expense, or an asset that is not money, a receivable or an advance."""
    return or_(FinAccountHead.head_type == "EXPENSE", and_(FinAccountHead.head_type == "ASSET", FinAccountHead.kind == ""))


@router.get("/heads")
async def list_heads(search: Optional[str] = Query(None), head_type: Optional[str] = Query(None, alias="headType"),
                     posting_only: bool = Query(False, alias="postingOnly"), active_only: bool = Query(False, alias="activeOnly"),
                     cash_only: bool = Query(False, alias="cashOnly"), kind: Optional[str] = Query(None),
                     not_module_held: bool = Query(False, alias="notModuleHeld"),
                     spendable: bool = Query(False, description="Accounts a bill can be charged to"), skip: int = Query(0, ge=0),
                     limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("masters.view")
    stmt = _head_query(ctx, search, head_type, posting_only, active_only, cash_only)
    if kind:
        stmt = stmt.where(FinAccountHead.kind == kind)
    if not_module_held:
        stmt = stmt.where(FinAccountHead.id.notin_(module_balance_heads(ctx.tenant_id)))
    if spendable:
        stmt = stmt.where(spendable_heads())
    rows, total = await paginate(db, stmt, skip, limit)
    return page([head_dict(r[0]) for r in rows], total, skip, limit)


@router.get("/heads/export")
async def export_heads(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("masters.view")
    heads = (await db.execute(_head_query(ctx, None, None, False, False, False))).scalars().all()
    notes = ["SAMPLE CHART - not the city's official chart of accounts"] if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE" else []
    return csv_response("chart-of-accounts.csv", ["code", "name", "type", "parentCode", "posting", "kind", "active"],
                        [[h.code, h.name, h.head_type, h.parent_code or "", "yes" if h.is_posting else "no", h.kind, "yes" if h.is_active else "no"]
                         for h in heads], notes)


async def _check_head(db: AsyncSession, ctx: FinContext, code: str, head_type: str, parent_code: Optional[str], kind: str) -> None:
    if kind not in HEAD_KINDS:
        raise bad_request(f"'{kind}' is not a kind of account.")
    if kind in CASH_KINDS and head_type != "ASSET":
        raise bad_request("Cash and bank accounts are assets.")
    if parent_code:
        if parent_code == code:
            raise bad_request("An account cannot sit under itself.")
        parent = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.code == parent_code))
        if parent is None:
            raise bad_request(f"There is no account {parent_code} to put this under.")
        if parent.is_posting:
            raise bad_request(f"Account {parent_code} receives entries, so other accounts cannot sit under it. Choose a group account.")
        if parent.head_type != head_type:
            raise bad_request(f"Account {parent_code} is of a different type.")


async def _head(db: AsyncSession, ctx: FinContext, head_id: str) -> FinAccountHead:
    row = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == head_id))
    if row is None:
        raise not_found("This account was not found.")
    return row


async def _has_entries(db: AsyncSession, ctx: FinContext, column, value: str) -> bool:
    return bool(await db.scalar(select(FinVoucherLine.id).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                                .where(FinVoucherLine.tenant_id == ctx.tenant_id, column == value,
                                       FinVoucher.status.in_(("DRAFT", "SUBMITTED", "POSTED", "REJECTED"))).limit(1)))


async def _balance(db: AsyncSession, ctx: FinContext, head_id: str):
    return await db.scalar(select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0))
                           .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                           .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == head_id,
                                  FinVoucher.status == "POSTED")) or 0


@router.post("/heads", status_code=201)
async def create_head(payload: HeadCreate, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("masters.manage")
    if await db.scalar(select(FinAccountHead.id).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.code == payload.code)):
        raise conflict(f"Account code {payload.code} is already used.")
    await _check_head(db, ctx, payload.code, payload.head_type, payload.parent_code, payload.kind)
    head = FinAccountHead(tenant_id=ctx.tenant_id, code=payload.code, name=payload.name, head_type=payload.head_type,
                          parent_code=payload.parent_code or None, is_posting=payload.is_posting, kind=payload.kind)
    db.add(head)
    await db.flush()
    audit(db, ctx, "HEAD_CREATED", "head", head.id, None, head_dict(head))
    await db.commit()
    return head_dict(head)


@router.put("/heads/{head_id}")
async def update_head(head_id: str, payload: HeadUpdate, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("masters.manage")
    head = await _head(db, ctx, head_id)
    before = head_dict(head)
    await _check_head(db, ctx, head.code, head.head_type, payload.parent_code, payload.kind)
    if not payload.is_posting and head.is_posting and await _has_entries(db, ctx, FinVoucherLine.account_head_id, head.id):
        raise conflict("This account already has entries, so it cannot become a group heading.")
    if not payload.is_active and head.is_active and await _balance(db, ctx, head.id) != 0:
        raise conflict("This account still has a balance. Move the balance out before closing the account.")
    head.name, head.parent_code, head.is_posting, head.kind, head.is_active = (
        payload.name, payload.parent_code or None, payload.is_posting, payload.kind, payload.is_active)
    audit(db, ctx, "HEAD_CHANGED", "head", head.id, before, head_dict(head))
    await db.commit()
    return head_dict(head)


@router.post("/heads/import")
async def import_heads(payload: HeadImport, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Loads or updates a chart from a file. Every row is checked first; nothing changes unless all of them are right."""
    ctx.require("masters.manage")
    try:
        rows = read_csv(payload.csv, ["code", "name", "type"])
    except ValueError as exc:
        raise bad_request(str(exc))
    existing = {h.code: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id))).scalars().all()}
    parsed: Dict[str, Dict] = {}
    errors: List[str] = []
    for number, r in enumerate(rows, start=2):
        code, name, head_type = r.get("code", ""), r.get("name", ""), r.get("type", "").upper()
        kind = r.get("kind", "").upper()
        posting = r.get("posting", "yes").lower() not in ("no", "false", "0", "n")
        if not code or len(code) > 20 or len(name) < 3:
            errors.append(f"Row {number}: needs a code (up to 20 characters) and a name.")
        elif code in parsed:
            errors.append(f"Row {number}: code {code} appears twice in the file.")
        elif head_type not in HEAD_TYPES:
            errors.append(f"Row {number}: type must be one of {', '.join(HEAD_TYPES)}.")
        elif kind not in HEAD_KINDS or (kind in CASH_KINDS and head_type != "ASSET"):
            errors.append(f"Row {number}: '{kind}' is not a kind this type of account can have.")
        elif code in existing and existing[code].head_type != head_type:
            errors.append(f"Row {number}: account {code} already exists with type {existing[code].head_type}; a type cannot change.")
        else:
            parsed[code] = {"name": name[:200], "head_type": head_type, "parent_code": r.get("parentcode") or None, "is_posting": posting,
                            "kind": kind, "row": number}
    for code, data in parsed.items():
        parent = data["parent_code"]
        if not parent:
            continue
        target = parsed.get(parent) or (existing.get(parent) and {"is_posting": existing[parent].is_posting, "head_type": existing[parent].head_type})
        if parent == code or not target:
            errors.append(f"Row {data['row']}: parent account {parent} is not in the file or the chart.")
        elif target["is_posting"] or target["head_type"] != data["head_type"]:
            errors.append(f"Row {data['row']}: parent {parent} must be a group account of the same type.")
    for code, data in parsed.items():
        old = existing.get(code)
        if old is not None and old.is_posting and not data["is_posting"] and await _has_entries(db, ctx, FinVoucherLine.account_head_id, old.id):
            errors.append(f"Row {data['row']}: account {code} has entries, so it cannot become a group heading.")
    if errors:
        more = f" (and {len(errors) - 10} more)" if len(errors) > 10 else ""
        raise bad_request("Nothing was loaded. " + " ".join(errors[:10]) + more)
    created = updated = retired = 0
    for code, data in parsed.items():
        data.pop("row")
        old = existing.get(code)
        if old is None:
            db.add(FinAccountHead(tenant_id=ctx.tenant_id, code=code, **data))
            created += 1
        else:
            for key, value in data.items():
                setattr(old, key, value)
            old.is_active = True
            updated += 1
    source = await get_setting(db, ctx.tenant_id, "chart.source")
    if payload.official:
        if source == "SAMPLE":
            for code, old in existing.items():
                if code not in parsed and old.is_active and not await _has_entries(db, ctx, FinVoucherLine.account_head_id, old.id):
                    old.is_active = False
                    retired += 1
        set_setting(db, ctx.tenant_id, "chart.source", "OFFICIAL", ctx.username, payload.reason)
    elif source == "NONE":
        set_setting(db, ctx.tenant_id, "chart.source", "SAMPLE", ctx.username, payload.reason)
    result = {"created": created, "updated": updated, "retired": retired}
    audit(db, ctx, "CHART_IMPORTED", "chart", None, None, {**result, "official": payload.official, "reason": payload.reason})
    await db.commit()
    return result


# ------------------------------------------------------------------------------------------------
# Funds and functions (the same shape: a code and a name)
# ------------------------------------------------------------------------------------------------

def code_name(row) -> Dict:
    return {"id": row.id, "code": row.code, "name": row.name, "isActive": row.is_active}


def _code_name_routes(path: str, model, noun: str, line_column=None):
    @router.get(f"/{path}")
    async def list_rows(search: Optional[str] = Query(None), active_only: bool = Query(False, alias="activeOnly"),
                        skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                        ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
        ctx.require("masters.view")
        stmt = select(model).where(model.tenant_id == ctx.tenant_id)
        if search and search.strip():
            like = f"%{search.strip()}%"
            stmt = stmt.where(or_(model.code.ilike(like), model.name.ilike(like)))
        if active_only:
            stmt = stmt.where(model.is_active.is_(True))
        rows, total = await paginate(db, stmt.order_by(model.code), skip, limit)
        return page([code_name(r[0]) for r in rows], total, skip, limit)

    @router.post(f"/{path}", status_code=201)
    async def create_row(payload: CodeNameCreate, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
        ctx.require("masters.manage")
        code = payload.code.upper()
        if await db.scalar(select(model.id).where(model.tenant_id == ctx.tenant_id, model.code == code)):
            raise conflict(f"A {noun} with code {code} already exists.")
        row = model(tenant_id=ctx.tenant_id, code=code, name=payload.name)
        db.add(row)
        await db.flush()
        audit(db, ctx, f"{noun.upper()}_CREATED", noun, row.id, None, code_name(row))
        await db.commit()
        return code_name(row)

    @router.put(f"/{path}/{{row_id}}")
    async def update_row(row_id: str, payload: CodeNameUpdate, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
        ctx.require("masters.manage")
        row = await db.scalar(select(model).where(model.tenant_id == ctx.tenant_id, model.id == row_id))
        if row is None:
            raise not_found(f"This {noun} was not found.")
        before = code_name(row)
        row.name, row.is_active = payload.name, payload.is_active
        audit(db, ctx, f"{noun.upper()}_CHANGED", noun, row.id, before, code_name(row))
        await db.commit()
        return code_name(row)


_code_name_routes("funds", FinFund, "fund")
_code_name_routes("functions", FinFunction, "function")
_code_name_routes("functionaries", FinFunctionary, "functionary")


@router.get("/wards")
async def list_wards(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The city's wards, for tagging a voucher line with the place the money relates to."""
    ctx.require("masters.view")
    stmt = select(Ward).where(Ward.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(Ward.ward_name.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(Ward.ward_number), skip, limit)
    return page([{"id": w.id, "number": w.ward_number, "name": w.ward_name} for (w,) in rows], total, skip, limit)


# ------------------------------------------------------------------------------------------------
# Financial years and months
# ------------------------------------------------------------------------------------------------

def period_dict(p: FinPeriod, pending: int = 0) -> Dict:
    return {"id": p.id, "month": p.month, "startDate": p.start_date, "endDate": p.end_date, "status": p.status, "changedBy": p.changed_by,
            "changedAt": p.changed_at, "reason": p.change_reason, "waitingVouchers": pending}


@router.get("/years")
async def list_years(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("masters.view")
    stmt = select(FinYear).where(FinYear.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(FinYear.code.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(FinYear.start_date.desc()), skip, limit)
    now = today()
    items = []
    for (y,) in rows:
        closed = await db.scalar(select(func.count(FinPeriod.id)).where(FinPeriod.year_id == y.id, FinPeriod.status == "CLOSED")) or 0
        close = await db.scalar(select(FinYearClose.status).where(FinYearClose.year_id == y.id)
                                .order_by(FinYearClose.prepared_at.desc()).limit(1))
        items.append({"id": y.id, "code": y.code, "startDate": y.start_date, "endDate": y.end_date, "closedMonths": closed,
                      "isCurrent": y.start_date <= now <= y.end_date, "closeStatus": close})
    return page(items, total, skip, limit)


async def create_year_rows(db: AsyncSession, tenant_id: str, start_year: int) -> FinYear:
    months = months_of_year(start_year)
    year = FinYear(tenant_id=tenant_id, code=f"{start_year}-{str(start_year + 1)[-2:]}", start_date=months[0][1], end_date=months[-1][2])
    db.add(year)
    await db.flush()
    for month, start, end in months:
        db.add(FinPeriod(tenant_id=tenant_id, year_id=year.id, month=month, start_date=start, end_date=end))
    await db.flush()
    return year


@router.post("/years", status_code=201)
async def create_year(payload: YearCreate, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("masters.manage")
    code = f"{payload.start_year}-{str(payload.start_year + 1)[-2:]}"
    if await db.scalar(select(FinYear.id).where(FinYear.tenant_id == ctx.tenant_id, FinYear.code == code)):
        raise conflict(f"The financial year {code} is already open.")
    year = await create_year_rows(db, ctx.tenant_id, payload.start_year)
    audit(db, ctx, "YEAR_OPENED", "year", year.id, None, {"code": year.code})
    await db.commit()
    return {"id": year.id, "code": year.code, "startDate": year.start_date, "endDate": year.end_date}


@router.get("/years/{year_id}/periods")
async def list_periods(year_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The twelve months of one year (a fixed list, so it is not paged)."""
    ctx.require("masters.view")
    periods = (await db.execute(select(FinPeriod).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.year_id == year_id)
                                .order_by(FinPeriod.start_date))).scalars().all()
    if not periods:
        raise not_found("This financial year was not found.")
    out = []
    for p in periods:
        pending = await db.scalar(select(func.count(FinVoucher.id)).where(
            FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "SUBMITTED",
            FinVoucher.voucher_date >= p.start_date, FinVoucher.voucher_date <= p.end_date)) or 0
        out.append(period_dict(p, pending))
    return out


async def _period(db: AsyncSession, ctx: FinContext, period_id: str) -> FinPeriod:
    p = await db.scalar(select(FinPeriod).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.id == period_id).with_for_update())
    if p is None:
        raise not_found("This month was not found.")
    return p


@router.post("/periods/{period_id}/close")
async def close_period(period_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("period.close")
    p = await _period(db, ctx, period_id)
    if p.status == "CLOSED":
        raise conflict("This month is already closed.")
    if p.end_date >= today():
        raise bad_request("A month can be closed only after it has ended.")
    earlier = await db.scalar(select(FinPeriod.month).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "OPEN",
                                                            FinPeriod.end_date < p.start_date).order_by(FinPeriod.start_date).limit(1))
    if earlier:
        raise conflict(f"Close the earlier months first: {earlier} is still open.")
    waiting = await db.scalar(select(func.count(FinVoucher.id)).where(
        FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "SUBMITTED",
        FinVoucher.voucher_date >= p.start_date, FinVoucher.voucher_date <= p.end_date)) or 0
    if waiting:
        raise conflict(f"{waiting} voucher(s) dated in this month are waiting for approval. Approve or reject them first.")
    from .closing import month_checks  # closing.py builds on the masters, so it is loaded when needed
    failed = [c for c in await month_checks(db, ctx, p) if c["blocking"] and not c["ok"]]
    if failed:
        raise conflict(f"{failed[0]['label']}: {failed[0]['detail']}")
    p.status, p.changed_by, p.changed_at, p.change_reason = "CLOSED", ctx.username, utcnow(), payload.reason
    audit(db, ctx, "PERIOD_CLOSED", "period", p.id, None, {"month": p.month, "reason": payload.reason})
    await db.commit()
    return period_dict(p)


@router.post("/periods/{period_id}/reopen")
async def reopen_period(period_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("period.reopen")
    p = await _period(db, ctx, period_id)
    if p.status != "CLOSED":
        raise conflict("This month is not closed.")
    later = await db.scalar(select(FinPeriod.month).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "CLOSED",
                                                          FinPeriod.start_date > p.end_date).order_by(FinPeriod.start_date.desc()).limit(1))
    if later:
        raise conflict(f"Reopen the later months first: {later} is closed.")
    if await db.scalar(select(FinYearClose.id).where(FinYearClose.year_id == p.year_id, FinYearClose.status == "CLOSED").limit(1)):
        raise conflict("The year is closed. Reopen the year itself, under Month and year close.")
    p.status, p.changed_by, p.changed_at, p.change_reason = "OPEN", ctx.username, utcnow(), payload.reason
    audit(db, ctx, "PERIOD_REOPENED", "period", p.id, None, {"month": p.month, "reason": payload.reason})
    await db.commit()
    return period_dict(p)

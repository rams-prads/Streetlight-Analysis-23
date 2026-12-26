"""
Offices and codes (FIN-FR-001). Ward or zone offices that keep their own accounts, consolidated at head office; which codes a
voucher must carry; and the account codes other modules use, published in one list.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS
from app.core.module_kit import bad_request, conflict, forbidden, not_found, page, paginate, today
from app.core.ptx_calc import money
from app.db.fin_models import FinAccountHead, FinBudget, FinBudgetLine, FinFunction, FinFund, FinHeadMap, FinPeriod, FinVoucher, FinYear
from app.db.fin_office_models import FinLineCode, FinOffice, FinOfficeAccount, FinOfficeWard
from app.db.models import Ward, Zone
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import CodeRulesIn, OfficeIn
from .codes import by_office, offices
from .common import FinContext, audit, csv_response, fin_context, get_setting, set_setting
from .posting import module_setup, source_codes
from .sources import MODULES
from .statements import _chart, _within

router = APIRouter()
ZERO = Decimal("0.00")
CONSOLIDATED = {"income-expenditure": "Income and expenditure", "balance-sheet": "Balance sheet"}


# ------------------------------------------------------------------------------------------------
# The rules
# ------------------------------------------------------------------------------------------------

async def _rules(db: AsyncSession, ctx: FinContext) -> Dict:
    return {**await get_setting(db, ctx.tenant_id, "codes.rules"),
            "hasHead": bool(await db.scalar(select(FinOffice.id).where(FinOffice.tenant_id == ctx.tenant_id, FinOffice.is_head.is_(True)).limit(1))),
            "used": bool(await db.scalar(select(FinLineCode.voucher_line_id).where(FinLineCode.tenant_id == ctx.tenant_id,
                                                                                    FinLineCode.office_id.isnot(None)).limit(1)))}


@router.get("/code-rules")
async def code_rules(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("masters.view")
    return await _rules(db, ctx)


@router.put("/code-rules")
async def change_code_rules(payload: CodeRulesIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """The start date is fixed once an office has entries: changing it would move money between offices that has been reported."""
    ctx.require("masters.manage")
    now = await _rules(db, ctx)
    since = payload.offices_from.isoformat() if payload.offices_from else None
    if since != now["officesFrom"]:
        if now["used"]:
            raise conflict("Offices already have entries, so the date their accounts began cannot change.")
        if since and not now["hasHead"]:
            raise bad_request("Add the offices first; the first one added is the head office.")
        if since and await db.scalar(select(FinPeriod.id).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.start_date <= payload.offices_from,
                                                                FinPeriod.end_date >= payload.offices_from, FinPeriod.status == "CLOSED").limit(1)):
            raise bad_request("That month is closed. Choose a date in an open month.")
    value = {"functionary": payload.functionary, "ward": payload.ward, "officesFrom": since}
    set_setting(db, ctx.tenant_id, "codes.rules", value, ctx.username, "Codes on vouchers changed")
    audit(db, ctx, "CODE_RULES", "settings", None, {k: now[k] for k in value}, value)
    await db.commit()
    return await _rules(db, ctx)


# ------------------------------------------------------------------------------------------------
# Offices
# ------------------------------------------------------------------------------------------------

async def _with_others(db: AsyncSession, ctx: FinContext, *conditions) -> Dict[Optional[str], Decimal]:
    """Each office's account with the others: more than nothing is owed to it, less is owed by it. They add up to nothing."""
    out: Dict[Optional[str], Decimal] = {}
    for office, _, net in await by_office(db, ctx.tenant_id, *conditions):
        out[office] = out.get(office, ZERO) - net
    return out


async def _view(db: AsyncSession, ctx: FinContext, rows: List[FinOffice]) -> List[Dict]:
    ids = [o.id for o in rows] or [""]
    wards = (await db.execute(select(FinOfficeWard.office_id, Ward).join(Ward, Ward.id == FinOfficeWard.ward_id)
                              .where(FinOfficeWard.tenant_id == ctx.tenant_id, FinOfficeWard.office_id.in_(ids)).order_by(Ward.ward_number))).all()
    accounts = (await db.execute(select(FinOfficeAccount.office_id, FinAccountHead).join(FinAccountHead, FinAccountHead.id == FinOfficeAccount.account_head_id)
                                 .where(FinOfficeAccount.tenant_id == ctx.tenant_id, FinOfficeAccount.office_id.in_(ids))
                                 .order_by(FinAccountHead.code))).all()
    owed = await _with_others(db, ctx) if ctx.can("books.view") else {}
    return [{"id": o.id, "code": o.code, "name": o.name, "isHead": o.is_head, "isActive": o.is_active,
             "wards": [{"id": w.id, "number": w.ward_number, "name": w.ward_name} for office, w in wards if office == o.id],
             "accounts": [{"id": h.id, "code": h.code, "name": h.name} for office, h in accounts if office == o.id],
             "withOthers": float(owed.get(None if o.is_head else o.id, ZERO)) if ctx.can("books.view") else None} for o in rows]


@router.get("/offices")
async def list_offices(search: Optional[str] = Query(None), active_only: bool = Query(False, alias="activeOnly"), skip: int = Query(0, ge=0),
                       limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("masters.view")
    stmt = select(FinOffice).where(FinOffice.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinOffice.code.ilike(like), FinOffice.name.ilike(like)))
    if active_only:
        stmt = stmt.where(FinOffice.is_active.is_(True))
    rows, total = await paginate(db, stmt.order_by(FinOffice.is_head.desc(), FinOffice.code), skip, limit)
    unassigned = await db.scalar(select(func.count(Ward.id)).where(
        Ward.tenant_id == ctx.tenant_id, Ward.id.notin_(select(FinOfficeWard.ward_id).where(FinOfficeWard.tenant_id == ctx.tenant_id)))) or 0
    return {**page(await _view(db, ctx, [r[0] for r in rows]), total, skip, limit), "wardsAtHead": unassigned}


async def _store(db: AsyncSession, ctx: FinContext, office: FinOffice, wards: List[str], accounts: List[str]) -> None:
    """Which wards and which cash and bank accounts belong to the office. Entries already written stay where they are."""
    wards, accounts = list(dict.fromkeys(wards)), list(dict.fromkeys(accounts))
    if office.is_head and (wards or accounts):
        raise bad_request("Head office has every ward and account that no other office has. There is nothing to choose for it.")
    known = set((await db.execute(select(Ward.id).where(Ward.tenant_id == ctx.tenant_id, Ward.id.in_(wards or [""])))).scalars().all())
    if known != set(wards):
        raise bad_request("One of the wards was not found in this city.")
    cash = set((await db.execute(select(FinAccountHead.id).where(
        FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id.in_(accounts or [""]), FinAccountHead.kind.in_(CASH_KINDS),
        FinAccountHead.is_posting.is_(True)))).scalars().all())
    if cash != set(accounts):
        raise bad_request("An office can keep only cash and bank accounts.")
    for model, column, ids, what in ((FinOfficeWard, FinOfficeWard.ward_id, wards, "ward"), (FinOfficeAccount, FinOfficeAccount.account_head_id, accounts, "account")):
        taken = await db.scalar(select(FinOffice.name).join(model, model.office_id == FinOffice.id)
                                .where(model.tenant_id == ctx.tenant_id, column.in_(ids or [""]), model.office_id != office.id).limit(1))
        if taken:
            raise conflict(f"One of the {what}s belongs to {taken}. Take it out there first.")
        await db.execute(delete(model).where(model.tenant_id == ctx.tenant_id, model.office_id == office.id))
    db.add_all([FinOfficeWard(tenant_id=ctx.tenant_id, office_id=office.id, ward_id=w) for w in wards]
               + [FinOfficeAccount(tenant_id=ctx.tenant_id, office_id=office.id, account_head_id=a) for a in accounts])
    await db.flush()


async def add_office(db: AsyncSession, ctx: FinContext, p: OfficeIn, zone_id: Optional[str] = None) -> FinOffice:
    code = p.code.upper()
    if await db.scalar(select(FinOffice.id).where(FinOffice.tenant_id == ctx.tenant_id, FinOffice.code == code)):
        raise conflict(f"An office with code {code} already exists.")
    first = not await db.scalar(select(FinOffice.id).where(FinOffice.tenant_id == ctx.tenant_id).limit(1))
    office = FinOffice(tenant_id=ctx.tenant_id, code=code, name=p.name, is_head=first, zone_id=zone_id, is_active=True)
    db.add(office)
    await db.flush()
    await _store(db, ctx, office, p.ward_ids, p.account_head_ids)
    audit(db, ctx, "OFFICE_CREATED", "office", office.id, None, {"code": code, "name": p.name, "wards": len(p.ward_ids)})
    return office


@router.post("/offices", status_code=201)
async def create_office(payload: OfficeIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("masters.manage")
    office = await add_office(db, ctx, payload)
    await db.commit()
    return (await _view(db, ctx, [office]))[0]


async def offices_from_zones(db: AsyncSession, ctx: FinContext) -> int:
    """A head office if there is none, and one office for each zone of the city that has none, with the zone's wards."""
    if not await db.scalar(select(FinOffice.id).where(FinOffice.tenant_id == ctx.tenant_id).limit(1)):
        await add_office(db, ctx, OfficeIn(code="HO", name="Head office"))
    have = set((await db.execute(select(FinOffice.zone_id).where(FinOffice.tenant_id == ctx.tenant_id))).scalars().all())
    codes = set((await db.execute(select(FinOffice.code).where(FinOffice.tenant_id == ctx.tenant_id))).scalars().all())
    taken = set((await db.execute(select(FinOfficeWard.ward_id).where(FinOfficeWard.tenant_id == ctx.tenant_id))).scalars().all())
    made = 0
    for zone in (await db.execute(select(Zone).where(Zone.tenant_id == ctx.tenant_id).order_by(Zone.code))).scalars().all():
        wards = [w for w in (await db.execute(select(Ward.id).where(Ward.tenant_id == ctx.tenant_id, Ward.zone_id == zone.id))).scalars().all() if w not in taken]
        code = "".join(c for c in zone.code.upper() if c.isalnum() or c == "-")[:20]
        if zone.id in have or code in codes or not wards or not code:
            continue
        name = zone.name if "zon" in zone.name.lower() else f"{zone.name} zone"
        await add_office(db, ctx, OfficeIn(code=code, name=f"{name} office"[:120], ward_ids=wards), zone.id)
        made += 1
    return made


@router.post("/offices/from-zones", status_code=201)
async def make_from_zones(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("masters.manage")
    made = await offices_from_zones(db, ctx)
    if not made:
        raise conflict("Every zone that has wards already has an office, or the city has no zones on record.")
    await db.commit()
    return {"made": made}


@router.put("/offices/{office_id}")
async def change_office(office_id: str, payload: OfficeIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("masters.manage")
    office = await db.scalar(select(FinOffice).where(FinOffice.tenant_id == ctx.tenant_id, FinOffice.id == office_id).with_for_update())
    if office is None:
        raise not_found("This office was not found.")
    if payload.code.upper() != office.code:
        raise bad_request("An office keeps its code. Change its name instead.")
    if not payload.is_active:
        if office.is_head:
            raise conflict("Head office cannot be closed.")
        if payload.ward_ids or payload.account_head_ids:
            raise bad_request("Take the wards and accounts out of an office before closing it.")
        if (await _with_others(db, ctx)).get(office.id, ZERO):
            raise conflict("This office still owes, or is owed by, the others. Move its balances by a voucher before closing it.")
    before = {"name": office.name, "isActive": office.is_active}
    office.name, office.is_active = payload.name, payload.is_active
    await _store(db, ctx, office, payload.ward_ids, payload.account_head_ids)
    audit(db, ctx, "OFFICE_CHANGED", "office", office.id, before, {"name": office.name, "isActive": office.is_active, "wards": len(payload.ward_ids)})
    await db.commit()
    return (await _view(db, ctx, [office]))[0]


# ------------------------------------------------------------------------------------------------
# Consolidation: every office side by side, what is eliminated, and the city
# ------------------------------------------------------------------------------------------------

async def consolidation(db: AsyncSession, ctx: FinContext, kind: str, year_id: Optional[str], fund_id: Optional[str]) -> Dict:
    ctx.require("statements.view")
    if kind not in CONSOLIDATED:
        raise not_found("There is no such statement.")
    now = today()
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.id == year_id) if year_id else
                           select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.start_date <= now, FinYear.end_date >= now))
    if year is None:
        raise bad_request("Open a financial year first, under Setup, Financial years.")
    if year.start_date > now:
        raise bad_request(f"{year.code} has not started.")
    end = min(year.end_date, now)
    fund = None
    if fund_id:
        fund = await db.scalar(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == fund_id))
        if fund is None:
            raise bad_request("Choose a fund.")
    known = await offices(db, ctx.tenant_id)
    if known.head is None:
        return {"kind": kind, "title": CONSOLIDATED[kind], "yearId": year.id, "yearCode": year.code, "to": end, "offices": [], "sections": [],
                "eliminated": 0.0, "ok": True, "fundName": fund.name if fund else "All funds together"}
    chart = await _chart(db, ctx)
    conditions = ([FinVoucher.fund_id == fund_id] if fund_id else []) + (
        _within(year.start_date, end) if kind == "income-expenditure" else [FinVoucher.voucher_date <= end])
    nets = await by_office(db, ctx.tenant_id, *conditions)
    order = sorted(known.by_id.values(), key=lambda o: (not o.is_head, o.code))
    place = {(None if o.is_head else o.id): n for n, o in enumerate(order)}
    blank = [ZERO] * len(order)
    plan = (("INCOME", "Income", -1), ("EXPENSE", "Expenditure", 1)) if kind == "income-expenditure" else \
        (("LIABILITY", "Municipal fund and liabilities", -1), ("ASSET", "Assets", 1))
    groups: Dict[str, Dict[str, Dict]] = {key: {} for key, _, _ in plan}
    result, gap = list(blank), list(blank)
    for office, head_id, net in nets:
        head, n = chart.by_id[head_id], place[office]
        gap[n] += net
        if head.head_type in ("INCOME", "EXPENSE"):
            result[n] -= net
        if head.head_type not in groups:
            continue
        group = chart.group(head)
        row = groups[head.head_type].setdefault(group.code, {"code": group.code, "name": group.name, "values": list(blank)})
        row["values"][n] += -net if head.head_type in ("INCOME", "LIABILITY") else net

    def line(code: str, name: str, values: List[Decimal], eliminated: Decimal = ZERO, between: bool = False) -> Dict:
        return {"code": code, "name": name, "values": [float(money(v)) for v in values], "eliminated": float(money(eliminated)),
                "total": float(money(sum(values, ZERO) + eliminated)), "between": between}

    sections = []
    for key, label, _ in plan:
        rows = [line(r["code"], r["name"], r["values"]) for _, r in sorted(groups[key].items()) if any(r["values"])]
        if kind == "balance-sheet":
            if key == "LIABILITY" and any(result):
                rows.append(line("", "Surplus or deficit not yet moved to the municipal fund", result))
            owed = [max(g, ZERO) if key == "LIABILITY" else max(-g, ZERO) for g in gap]
            if any(owed):
                rows.append(line("", "Owed to the other offices" if key == "LIABILITY" else "Owed by the other offices", owed, -sum(owed, ZERO), True))
        sections.append({"key": key, "label": label, "rows": rows, "total": {
            "values": [float(money(sum((Decimal(str(r["values"][n])) for r in rows), ZERO))) for n in range(len(order))],
            "eliminated": float(money(sum((Decimal(str(r["eliminated"])) for r in rows), ZERO))),
            "total": float(money(sum((Decimal(str(r["total"])) for r in rows), ZERO)))}})
    if kind == "income-expenditure":
        sections.append({"key": "RESULT", "label": "", "rows": [], "total": {
            "label": "Surplus (or deficit, if negative)", "values": [float(money(v)) for v in result], "eliminated": 0.0,
            "total": float(money(sum(result, ZERO)))}})
        ok = sum(gap, ZERO) == ZERO
    else:
        left, right = sections[0]["total"], sections[1]["total"]
        ok = left["values"] == right["values"] and left["total"] == right["total"] and sum(gap, ZERO) == ZERO
    return {"kind": kind, "title": CONSOLIDATED[kind], "yearId": year.id, "yearCode": year.code, "to": end,
            "offices": [{"id": o.id, "code": o.code, "name": o.name, "isHead": o.is_head} for o in order], "sections": sections,
            "eliminated": float(money(sum((max(g, ZERO) for g in gap), ZERO))) if kind == "balance-sheet" else 0.0, "ok": ok,
            "since": known.since, "fundName": fund.name if fund else "All funds together"}


@router.get("/offices/consolidation")
async def get_consolidation(kind: str = Query("balance-sheet"), year_id: Optional[str] = Query(None, alias="yearId"),
                            fund_id: Optional[str] = Query(None, alias="fundId"), ctx: FinContext = Depends(fin_context),
                            db: AsyncSession = Depends(get_read_db)):
    return await consolidation(db, ctx, kind, year_id, fund_id)


@router.get("/offices/consolidation/export")
async def export_consolidation(kind: str = Query("balance-sheet"), year_id: Optional[str] = Query(None, alias="yearId"),
                               fund_id: Optional[str] = Query(None, alias="fundId"), ctx: FinContext = Depends(fin_context),
                               db: AsyncSession = Depends(get_read_db)):
    c = await consolidation(db, ctx, kind, year_id, fund_id)
    if not c["offices"]:
        raise bad_request("No offices are set up yet.")
    body: List[List] = []

    def put(code, name, row):
        body.append([code, name] + [f"{v:.2f}" for v in row["values"]] + [f"{row['eliminated']:.2f}", f"{row['total']:.2f}"])

    for section in c["sections"]:
        if section["label"]:
            body.append(["", section["label"].upper()])
        for row in section["rows"]:
            put(row["code"], row["name"], row)
        put("", section["total"].get("label") or f"Total {section['label'].lower()}", section["total"])
    notes = [f"{c['title']} by office, {c['yearCode']} up to {c['to']}, {c['fundName']}"]
    if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE":
        notes.insert(0, "SAMPLE CHART - not the city's official chart of accounts")
    return csv_response(f"consolidation-{kind}-{c['yearCode']}.csv", ["code", "particulars"] + [o["name"] for o in c["offices"]] + ["eliminated", "city"],
                        body, notes)


# ------------------------------------------------------------------------------------------------
# Account codes for the other modules
# ------------------------------------------------------------------------------------------------

async def account_codes(db: AsyncSession, tenant_id: str, module: Optional[str] = None) -> List[Dict]:
    """Every account a module may name, with what each module uses it for and whether this year's budget has it (interface I-24)."""
    used: Dict[str, List[Dict]] = {}
    for m in MODULES.values():
        if module and m.code != module:
            continue
        labels = dict(await source_codes(db, tenant_id, m))
        setup = await module_setup(db, tenant_id, m.code)
        fund = await db.scalar(select(FinFund.code).where(FinFund.id == (setup.get("fundId") or "")))
        function = await db.scalar(select(FinFunction.code).where(FinFunction.id == (setup.get("functionId") or "")))
        for code, head_id in (await db.execute(select(FinHeadMap.source_code, FinHeadMap.account_head_id).where(
                FinHeadMap.tenant_id == tenant_id, FinHeadMap.module == m.code).order_by(FinHeadMap.source_code))).all():
            used.setdefault(head_id, []).append({"module": m.code, "moduleName": m.name, "code": code, "what": labels.get(code, code), "fundCode": fund,
                                                 "functionCode": function})
    now = today()
    budgeted = set((await db.execute(select(FinBudgetLine.account_head_id).join(FinBudget, FinBudget.id == FinBudgetLine.budget_id)
                                     .join(FinYear, FinYear.id == FinBudget.year_id)
                                     .where(FinBudget.tenant_id == tenant_id, FinBudget.status == "APPROVED", FinYear.start_date <= now,
                                            FinYear.end_date >= now))).scalars().all())
    heads = (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == tenant_id, FinAccountHead.is_posting.is_(True),
                                                           FinAccountHead.is_active.is_(True)).order_by(FinAccountHead.code))).scalars().all()
    return [{"id": h.id, "code": h.code, "name": h.name, "headType": h.head_type, "inBudget": h.id in budgeted, "uses": used.get(h.id, [])}
            for h in heads if not module or h.id in used]


@router.get("/account-codes")
async def list_account_codes(module: Optional[str] = Query(None), search: Optional[str] = Query(None), budget_only: bool = Query(False, alias="budgetOnly"),
                             skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context),
                             db: AsyncSession = Depends(get_read_db)):
    """Read by any member of staff, whatever module they work in; citizens have no use for it."""
    if not ctx.roles - {"citizen"}:
        raise forbidden("Account codes are for the city's staff.")
    if module and module not in MODULES:
        raise bad_request("Choose a module that sends money to the books.")
    rows = await account_codes(db, ctx.tenant_id, module)
    if budget_only:
        rows = [r for r in rows if r["inBudget"]]
    if search and search.strip():
        word = search.strip().lower()
        rows = [r for r in rows if word in r["code"].lower() or word in r["name"].lower() or any(word in u["what"].lower() for u in r["uses"])]
    gaps = []
    for m in MODULES.values():
        have = set((await db.execute(select(FinHeadMap.source_code).where(FinHeadMap.tenant_id == ctx.tenant_id, FinHeadMap.module == m.code))).scalars().all())
        codes = [code for code, _ in await source_codes(db, ctx.tenant_id, m)]
        gaps.append({"code": m.code, "name": m.name, "codes": len(codes), "missing": sum(1 for c in codes if c not in have)})
    return {**page(rows[skip:skip + limit], len(rows), skip, limit), "modules": gaps}


@router.get("/account-codes/export")
async def export_account_codes(module: Optional[str] = Query(None), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    if not ctx.roles - {"citizen"}:
        raise forbidden("Account codes are for the city's staff.")
    rows = await account_codes(db, ctx.tenant_id, module)
    notes = [f"Account codes as they stand on {today()}"]
    if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE":
        notes.insert(0, "SAMPLE CHART - not the city's official chart of accounts")
    body = []
    for r in rows:
        for u in r["uses"] or [{}]:
            body.append([r["code"], r["name"], r["headType"], "yes" if r["inBudget"] else "no", u.get("module", ""), u.get("code", ""), u.get("what", ""),
                         u.get("fundCode") or "", u.get("functionCode") or ""])
    return csv_response("account-codes.csv", ["account", "name", "type", "in budget", "module", "module code", "used for", "fund", "function"], body, notes)

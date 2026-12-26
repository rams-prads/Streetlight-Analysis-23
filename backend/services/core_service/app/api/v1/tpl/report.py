"""The report (SRS TPL-FR-022): applications by step and time limit, layouts, old plots, violations and removals, development rights, and hoarding money."""
import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, today
from app.core.tpl_calc import ZERO, money
from app.core.uch_calc import month_end, month_start, months_between
from app.db.session import get_read_db
from app.db.tpl_land_models import TplDrive, TplGoods, TplPlot, TplRoadWork, TplTaking, TplTdr, TplTdrEntry
from app.db.tpl_models import TplCase, TplNotice
from app.db.tpl_money_models import TplLedger

from .cases import COMPONENTS, FLOWS, PERSON
from .common import TplContext, tpl_context, wards_of

router = APIRouter()
MOST_MONTHS = 24
ADVERTS = ("HOARDING", "BANNER")
#: an application that ended without what it asked for
NOT_GIVEN = ("REFUSED", "WITHDRAWN")


def decided_on(kind: str, closed: Optional[datetime.date], issued: Optional[datetime.date]) -> Optional[datetime.date]:
    """The day it was over for the office. A hoarding that ran out is open again for its removal, but it was permitted on its own day."""
    return closed or (issued if FLOWS[kind].group == "ADVERTS" else None)


def financial_year(day: datetime.date) -> datetime.date:
    return datetime.date(day.year if day.month >= 4 else day.year - 1, 4, 1)


@router.get("/report")
async def report(from_month: Optional[datetime.date] = Query(None, alias="fromMonth"), to_month: Optional[datetime.date] = Query(None, alias="toMonth"), ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """The figures for some months, by month, kind and ward. What is open is always as of today. The default is this financial year, from the first month with an application."""
    ctx.require("report.view")
    t, day, C, L = ctx.tenant_id, today(), TplCase, TplLedger
    if from_month is None:
        begun = await db.scalar(select(func.min(C.opened_on)).where(C.tenant_id == t))
        from_month = max(financial_year(day), month_start(begun)) if begun else day
    first, last = month_start(from_month), month_end(to_month or day)
    if last < first or len(months_between(first, last)) > MOST_MONTHS:
        raise bad_request(f"Choose up to {MOST_MONTHS} months, the first before the last.")

    def inside(d: Optional[datetime.date]) -> bool:
        return d is not None and first <= d <= last

    wards = await wards_of(db, t)
    cases = (await db.execute(select(C.case_no, C.kind, C.state, C.ward_id, C.opened_on, C.closed_on, C.issued_on, C.due_on, C.waits_for, C.valid_until, C.area_sqm).where(C.tenant_id == t))).all()
    kind_of = {c.case_no: c.kind for c in cases}
    paid = (await db.execute(select(L.ref_no, L.ward_id, L.entry_date, L.component, func.sum(-L.amount).label("amount")).where(L.tenant_id == t, L.txn_type == "PAYMENT", L.entry_date >= first, L.entry_date <= last).group_by(L.ref_no, L.ward_id, L.entry_date, L.component))).all()

    # month by month
    months: Dict[datetime.date, Dict[str, Any]] = {m: {"month": m, "text": f"{m:%b %Y}", "received": 0, "finished": 0, "found": 0, "settled": 0, "money": ZERO, "adverts": ZERO} for m in months_between(first, last)}
    kinds: Dict[str, Dict[str, Any]] = {f.kind: {"kind": f.kind, "kindText": f.label, "group": f.group, "received": 0, "finished": 0, "given": 0, "notGiven": 0, "days": [], "open": 0, "late": 0, "withApplicant": 0, "steps": defaultdict(lambda: [0, 0]), "money": ZERO} for f in FLOWS.values()}
    by_ward: Dict[Optional[str], Dict[str, Any]] = {w.id: {"wardNumber": w.ward_number, "wardName": w.ward_name, "received": 0, "finished": 0, "open": 0, "late": 0, "violations": 0, "money": ZERO} for w in wards.values()}
    unplaced = {"wardNumber": None, "wardName": "Ward not known", "received": 0, "finished": 0, "open": 0, "late": 0, "violations": 0, "money": ZERO}
    for c in cases:
        k, ward, enforce = kinds[c.kind], by_ward.get(c.ward_id, unplaced), FLOWS[c.kind].group == "ENFORCE"
        over = decided_on(c.kind, c.closed_on, c.issued_on)
        if inside(c.opened_on):
            k["received"] += 1
            months[month_start(c.opened_on)]["found" if enforce else "received"] += 1
            ward["violations" if enforce else "received"] += 1
        if inside(over):
            k["finished"] += 1
            k["given" if c.state not in NOT_GIVEN else "notGiven"] += 1
            k["days"].append((over - c.opened_on).days)
            months[month_start(over)]["settled" if enforce else "finished"] += 1
            if not enforce:
                ward["finished"] += 1
        if c.closed_on is None:
            late = c.due_on is not None and c.due_on < day and c.waits_for != PERSON
            k["open"] += 1
            k["late"] += late
            k["withApplicant"] += c.waits_for == PERSON
            step = k["steps"][c.state]
            step[0] += 1
            step[1] += late
            if not enforce:
                ward["open"] += 1
                ward["late"] += late
    parts: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    for p in paid:
        amount, kind = money(p.amount), kind_of.get(p.ref_no)
        months[month_start(p.entry_date)]["money"] += amount
        parts[p.component] += amount
        by_ward.get(p.ward_id, unplaced)["money"] += amount
        if kind:
            kinds[kind]["money"] += amount
            if kind in ADVERTS:
                months[month_start(p.entry_date)]["adverts"] += amount

    def in_words(k: Dict[str, Any]) -> Dict[str, Any]:
        flow, order = FLOWS[k["kind"]], [s for s, *_ in FLOWS[k["kind"]].steps]
        steps = sorted(k["steps"].items(), key=lambda x: order.index(x[0]) if x[0] in order else len(order))
        days = k["days"]
        return {**k, "days": round(sum(days) / len(days)) if days else None, "steps": [{"code": s, "text": flow.state_text(s)[0], "count": n, "late": late} for s, (n, late) in steps]}

    asked = [in_words(k) for k in kinds.values() if k["group"] != "ENFORCE"]
    broken = [in_words(k) for k in kinds.values() if k["group"] == "ENFORCE"]
    total = {key: sum(k[key] for k in asked) for key in ("received", "finished", "given", "notGiven", "open", "late", "withApplicant")}
    took = [d for k in kinds.values() if k["group"] != "ENFORCE" for d in k["days"]]
    return {
        "from": first, "to": last, "months": list(months.values()), "totals": {**total, "days": round(sum(took) / len(took)) if took else None, "money": sum((m["money"] for m in months.values()), ZERO)},
        "kinds": asked, "enforcement": {**await _enforcement(db, t, first, last), "kinds": broken}, "layouts": await _layouts(db, t, first, last, cases), "tdr": await _rights(db, t, first, last), "roads": await _roads(db, t),
        "adverts": _adverts(cases, kinds, day), "money": sorted(({"code": c, "text": COMPONENTS.get(c, (c, c))[0], "amount": v} for c, v in parts.items() if v), key=lambda x: -x["amount"]),
        "wards": sorted(by_ward.values(), key=lambda w: w["wardNumber"]) + ([unplaced] if any(unplaced[k] for k in ("received", "finished", "open", "violations", "money")) else []),
    }


async def _enforcement(db: AsyncSession, t: str, first: datetime.date, last: datetime.date) -> Dict[str, Any]:
    """Notices, removals and what they ended in, over the months; goods as they stand today."""
    C, N, G = TplCase, TplNotice, TplGoods
    kinds = [f.kind for f in FLOWS.values() if f.group == "ENFORCE"]
    ended = (await db.execute(select(C.kind, C.state, func.count()).where(C.tenant_id == t, C.kind.in_(kinds), C.closed_on >= first, C.closed_on <= last).group_by(C.kind, C.state))).all()
    words: Dict[str, int] = defaultdict(int)
    for kind, state, n in ended:
        words[FLOWS[kind].state_text(state)[0]] += n
    return {
        "notices": await db.scalar(select(func.count()).select_from(N).where(N.tenant_id == t, N.ref_type == "CASE", N.issued_on >= first, N.issued_on <= last)) or 0,
        "drives": await db.scalar(select(func.count()).select_from(TplDrive).where(TplDrive.tenant_id == t, TplDrive.state == "DONE", TplDrive.planned_on >= first, TplDrive.planned_on <= last)) or 0,
        "goodsKept": await db.scalar(select(func.count()).select_from(G).where(G.tenant_id == t, G.state == "KEPT")) or 0,
        "ends": [{"text": w, "count": n} for w, n in sorted(words.items(), key=lambda x: -x[1])],
    }


async def _layouts(db: AsyncSession, t: str, first: datetime.date, last: datetime.date, cases: List[Any]) -> Dict[str, Any]:
    P, approved = TplPlot, {c.case_no for c in cases if c.kind == "LAYOUT" and c.state in ("WORKS", "FINAL", "DONE")}
    rows = (await db.execute(select(P.case_no, P.kind, P.mortgaged, P.released_on, P.deed_on, P.area_sqm).where(P.tenant_id == t))).all()
    rows = [p for p in rows if p.case_no in approved]
    plots, open_land = [p for p in rows if p.kind == "PLOT"], [p for p in rows if p.kind == "OPEN_SPACE"]
    return {
        "approved": len(approved), "works": sum(c.state in ("WORKS", "FINAL") for c in cases if c.kind == "LAYOUT"), "final": sum(c.state == "DONE" for c in cases if c.kind == "LAYOUT"),
        "plots": len(plots), "held": sum(p.mortgaged and p.released_on is None for p in plots), "released": sum(p.released_on is not None and first <= p.released_on <= last for p in plots),
        "openSqm": round(float(sum((p.area_sqm for p in open_land), Decimal(0))), 1), "givenSqm": round(float(sum((p.area_sqm for p in open_land if p.deed_on), Decimal(0))), 1),
    }


async def _rights(db: AsyncSession, t: str, first: datetime.date, last: datetime.date) -> Dict[str, Any]:
    E, T = TplTdrEntry, TplTdr
    moved = {k: Decimal(v or 0) for k, v in (await db.execute(select(E.kind, func.sum(E.sqm)).where(E.tenant_id == t, E.created_at >= first, E.created_at < last + datetime.timedelta(days=1)).group_by(E.kind))).all()}
    # rights bought from another certificate are not new rights
    bought = Decimal(await db.scalar(select(func.sum(T.rights_sqm)).where(T.tenant_id == t, T.why == "TRANSFER", T.issued_on >= first, T.issued_on <= last)) or 0)
    left = await db.scalar(select(func.sum(T.left_sqm)).where(T.tenant_id == t, T.state.in_(("ACTIVE", "STOPPED"))))
    return {"issuedSqm": round(float(moved.get("ISSUE", 0) - bought), 1), "usedSqm": round(float(-moved.get("USE", 0) - moved.get("BACK", 0)), 1), "soldSqm": round(float(-moved.get("OUT", 0)), 1), "leftSqm": round(float(left or 0), 1),
            "certificates": await db.scalar(select(func.count()).select_from(T).where(T.tenant_id == t, T.state.in_(("ACTIVE", "STOPPED")))) or 0}


async def _roads(db: AsyncSession, t: str) -> Dict[str, Any]:
    W, K = TplRoadWork, TplTaking
    state = dict((await db.execute(select(W.state, func.count()).where(W.tenant_id == t).group_by(W.state))).all())
    given, sqm = (await db.execute(select(func.count(), func.sum(K.given_sqm)).where(K.tenant_id == t, K.state == "GIVEN"))).one()
    asked = await db.scalar(select(func.count()).select_from(K).where(K.tenant_id == t, or_(K.state == "TOLD", K.state == "CHOSEN"))) or 0
    return {"going": sum(n for s, n in state.items() if s not in ("DRAFT", "DONE", "DROPPED")), "done": state.get("DONE", 0), "plotsGiven": given or 0, "givenSqm": round(float(sqm or 0), 1), "plotsLeft": asked}


def _adverts(cases: List[Any], kinds: Dict[str, Dict[str, Any]], day: datetime.date) -> Dict[str, Any]:
    up = [c for c in cases if c.kind == "HOARDING" and c.state == "LIVE"]
    soon = day + datetime.timedelta(days=30)
    return {"live": len(up), "endSoon": sum(c.valid_until is not None and c.valid_until <= soon for c in up), "ranOut": sum(c.kind == "HOARDING" and c.state == "EXPIRED" for c in cases),
            "unpermitted": kinds["ADVERT_OUT"]["open"], "received": sum((kinds[k]["money"] for k in ADVERTS), ZERO)}

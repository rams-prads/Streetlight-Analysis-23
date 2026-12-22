"""
Quarterly and annual RTI returns (Section 25 of the Act, SRS GRV-FR-024), worked out from the register: applications received,
transferred and decided, the sections information was refused under, appeals and what came of them, charges collected, and
penalties and disciplinary action, for the corporation and unit by unit. Filing a return keeps its figures as they were.

An application counts once: when it reached the office with its fee, and when it was first replied to or transferred. A second reply
after an appeal is part of that appeal, not a new decision.
"""
import datetime
from collections import Counter
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ptx_calc import financial_year_start
from app.db.grv_models import GrvRtiAppeal, GrvRtiApplication, GrvRtiEvent, GrvRtiPenalty, GrvRtiReturn, GrvRtiThirdParty, GrvRtiUnit
from app.db.session import get_read_db, get_write_db
from app.schemas.grv import RtiReturnFileIn
from .common import GrvContext, bad_request, conflict, dumps, get_setting, grv_context, loads, not_found, notify, page, people, short_name

router = APIRouter(prefix="/rti")
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
QUARTERS = {1: "April to June", 2: "July to September", 3: "October to December", 4: "January to March"}
Date = datetime.date
MONEY = (("charges", "application"), ("charges", "copies"), ("penalties", "amount"), ("penalties", "recovered"))


def _today() -> Date:
    return datetime.datetime.now(IST).date()


def _day(at: datetime.datetime) -> Date:
    return at.replace(tzinfo=datetime.timezone.utc).astimezone(IST).date()


def _year_code(start: Date) -> str:
    return f"{start.year}-{(start.year + 1) % 100:02d}"


def _quarter(year: int, q: int) -> Tuple[Date, Date]:
    """The first day of a quarter of the financial year that starts in April of `year`, and the first day after it."""
    first = 4 + 3 * (q - 1)
    start = Date(year, first, 1) if q < 4 else Date(year + 1, 1, 1)
    end = Date(year, first + 3, 1) if q < 3 else Date(year + 1, 1 if q == 3 else 4, 1)
    return start, end


def periods(first: Date, today: Date) -> List[Dict[str, Any]]:
    """Every quarter and year from the first application to now, the newest first, each year after its quarters."""
    out = []
    for year in range(financial_year_start(first).year, financial_year_start(today).year + 1):
        code = _year_code(Date(year, 4, 1))
        for q in range(1, 5):
            start, end = _quarter(year, q)
            if end > first and start <= today:
                out.append({"period": f"{code}-Q{q}", "kind": "QUARTER", "label": f"{QUARTERS[q]} {start.year}", "start": start, "end": end})
        out.append({"period": code, "kind": "YEAR", "label": f"Year {code}", "start": Date(year, 4, 1), "end": Date(year + 1, 4, 1)})
    return sorted(out, key=lambda p: (p["end"], p["kind"] == "YEAR"), reverse=True)


async def _all_periods(db: AsyncSession, tenant_id: str) -> List[Dict[str, Any]]:
    first = await db.scalar(select(func.min(GrvRtiApplication.received_at)).where(GrvRtiApplication.tenant_id == tenant_id))
    return periods(_day(first), _today()) if first else []


async def figures(db: AsyncSession, tenant_id: str, start: Date, end: Date) -> Dict[str, Any]:
    """Everything a return asks for, for the days from start up to but not including end (India time)."""
    async def rows(model, *conds):
        return (await db.execute(select(model).where(model.tenant_id == tenant_id, *conds))).scalars().all()

    apps = [a for a in await rows(GrvRtiApplication, GrvRtiApplication.received_at.is_not(None)) if _day(a.received_at) < end]
    closing: Dict[str, GrvRtiEvent] = {}
    deemed = 0
    E = GrvRtiEvent
    for e in sorted(await rows(E, E.action.in_(("REPLIED", "TRANSFERRED_OUT", "DEEMED_REFUSAL"))), key=lambda e: e.at):
        if e.action == "DEEMED_REFUSAL":
            deemed += start <= _day(e.at) < end
        else:
            closing.setdefault(e.application_id, e)  # the first reply; one after an appeal belongs to the appeal

    def tally(some: List[GrvRtiApplication]) -> Dict[str, int]:
        t = Counter({k: 0 for k in ("opening", "received", "transferred", "granted", "partly", "refused", "late", "closing")})
        for a in some:
            came, e = _day(a.received_at), closing.get(a.id)
            done = _day(e.at) if e else None
            t["received"] += came >= start
            t["opening"] += came < start and (done is None or done >= start)
            t["closing"] += done is None or done >= end
            if done and start <= done < end:
                data = loads(e.data_json, {}) or {}
                t["transferred" if e.action == "TRANSFERRED_OUT" else str(data.get("decision") or a.decision).lower()] += 1
                t["late"] += e.action == "REPLIED" and data.get("inTime") is False
        return dict(t)

    grounds: Counter = Counter()
    for a in apps:
        e = closing.get(a.id)
        if e and e.action == "REPLIED" and start <= _day(e.at) < end:
            data = loads(e.data_json, {}) or {}
            grounds.update(data["grounds"] if "grounds" in data else loads(a.refusal_grounds_json, []) or [])

    def within(at: Optional[datetime.datetime]) -> bool:
        return at is not None and start <= _day(at) < end

    appeals = {}
    for level, name in ((1, "first"), (2, "second")):
        t = Counter({k: 0 for k in ("opening", "received", "allowed", "partly", "dismissed", "closing")})
        for p in await rows(GrvRtiAppeal, GrvRtiAppeal.level == level):
            filed, decided = _day(p.filed_at), _day(p.decided_at) if p.decided_at else None
            if filed >= end:
                continue
            t["received"] += filed >= start
            t["opening"] += filed < start and (decided is None or decided >= start)
            t["closing"] += decided is None or decided >= end
            if decided and start <= decided < end:
                t[(p.decision or "dismissed").lower()] += 1
        appeals[name] = dict(t)

    def money(x) -> Decimal:
        return Decimal(str(x or 0)).quantize(Decimal("0.01"))

    every = await rows(GrvRtiApplication)
    penalties = [n for n in await rows(GrvRtiPenalty) if start <= n.order_date < end]
    units = sorted(await rows(GrvRtiUnit), key=lambda u: u.name_en)
    per_unit = [{"code": u.code, "nameEn": u.name_en, "nameTe": u.name_te, **tally([a for a in apps if a.unit_code == u.code])} for u in units]
    received = [a for a in apps if _day(a.received_at) >= start]
    return {
        "applications": {**tally(apps), "deemedRefusals": deemed, "lifeLiberty": sum(1 for a in received if a.life_liberty),
                         "bpl": sum(1 for a in received if a.is_bpl),
                         "thirdPartyNotices": sum(1 for t in await rows(GrvRtiThirdParty) if within(t.notice_at))},
        "grounds": [{"code": g, "count": n} for g, n in sorted(grounds.items(), key=lambda x: (-x[1], x[0]))],
        "appeals": appeals,
        "charges": {"application": sum((money(a.fee_amount) for a in every if a.fee_status == "PAID" and within(a.fee_paid_at)), Decimal("0.00")),
                    "copies": sum((money(a.copy_fee) for a in every if a.copy_fee_status == "PAID" and within(a.copy_fee_paid_at)), Decimal("0.00"))},
        "penalties": {"count": sum(1 for n in penalties if n.amount), "amount": sum((n.amount for n in penalties), Decimal("0.00")),
                      "recovered": sum((n.amount for n in await rows(GrvRtiPenalty, GrvRtiPenalty.status == "RECOVERED")
                                        if n.status_date and start <= n.status_date < end), Decimal("0.00")),
                      "disciplinary": sum(1 for n in penalties if n.disciplinary)},
        "units": [u for u in per_unit if any(u[k] for k in ("opening", "received", "closing"))],
    }


def _describe(p: Dict, filed: Optional[GrvRtiReturn], days: int, names: Dict[str, str]) -> Dict[str, Any]:
    today = _today()
    due = p["end"] + datetime.timedelta(days=days)
    state = "FILED" if filed else "RUNNING" if p["end"] > today else "TO_FILE"
    return {
        "period": p["period"], "kind": p["kind"], "label": p["label"], "from": p["start"], "to": p["end"] - datetime.timedelta(days=1),
        "status": state, "dueOn": due, "late": state == "TO_FILE" and today > due,
        "filedOn": filed.filed_on if filed else None, "reference": filed.reference if filed else None, "remarks": filed.remarks if filed else None,
        "filedByName": (short_name(names.get(filed.filed_by)) or filed.filed_by) if filed else None,
    }


async def _listing(db: AsyncSession, tenant_id: str) -> List[Dict[str, Any]]:
    days = int((await get_setting(db, tenant_id, "rti.time"))["returnDays"])
    filed = {r.period: r for r in (await db.execute(select(GrvRtiReturn).where(GrvRtiReturn.tenant_id == tenant_id))).scalars().all()}
    names = await people(db, [r.filed_by for r in filed.values()])
    return [_describe(p, filed.get(p["period"]), days, names) for p in await _all_periods(db, tenant_id)]


@router.get("/returns")
async def list_returns(search: Optional[str] = Query(None), view: str = Query("all", pattern="^(all|to_file|filed)$"), skip: int = Query(0, ge=0),
                       limit: int = Query(50, ge=1, le=100), ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rti.returns")
    found = await _listing(db, ctx.tenant_id)
    if view != "all":
        found = [p for p in found if p["status"] == view.upper()]
    if search and search.strip():
        word = search.strip().lower()
        found = [p for p in found if word in f"{p['label']} {p['period']} {p['reference'] or ''}".lower()]
    return page(found[skip:skip + limit], len(found), skip, limit)


async def _one(db: AsyncSession, tenant_id: str, period: str) -> Dict[str, Any]:
    p = next((x for x in await _listing(db, tenant_id) if x["period"] == period.strip().upper()), None)
    if p is None:
        raise not_found("There is no return for that period.")
    return p


@router.get("/returns/{period}")
async def get_return(period: str, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("rti.returns")
    p = await _one(db, ctx.tenant_id, period)
    kept = await db.scalar(select(GrvRtiReturn.figures_json).where(GrvRtiReturn.tenant_id == ctx.tenant_id, GrvRtiReturn.period == p["period"]))
    figs = loads(kept, {}) if kept else await figures(db, ctx.tenant_id, p["from"], p["to"] + datetime.timedelta(days=1))
    for part, key in MONEY if kept else ():  # kept as text, so exact
        figs[part][key] = Decimal(figs[part][key])
    return {**p, "canFile": p["status"] == "TO_FILE" and ctx.can("rti.returns_file"), "figures": figs}


@router.post("/returns/{period}/file", status_code=201)
async def file_return(period: str, payload: RtiReturnFileIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("rti.returns_file")
    p = await _one(db, ctx.tenant_id, period)
    if p["status"] == "FILED":
        raise conflict(f"The return for {p['label']} is already filed ({p['reference']}).")
    if p["status"] == "RUNNING":
        raise conflict(f"{p['label']} has not ended yet. It can be filed from {p['to'] + datetime.timedelta(days=1):%d %b %Y}.")
    if not p["to"] < payload.on <= _today():
        raise bad_request("Choose the day it was sent: after the period ended, and not in the future.")
    figs = await figures(db, ctx.tenant_id, p["from"], p["to"] + datetime.timedelta(days=1))
    db.add(GrvRtiReturn(tenant_id=ctx.tenant_id, period=p["period"], figures_json=dumps(figs), filed_on=payload.on, reference=payload.reference.strip(),
                        remarks=(payload.remarks or "").strip() or None, filed_by=ctx.username))
    try:
        await db.commit()
    except IntegrityError:  # someone filed it at the same moment
        await db.rollback()
        raise conflict(f"The return for {p['label']} is already filed.")
    return await get_return(p["period"], ctx=ctx, db=db)


async def waiting(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    due = [p for p in await _listing(db, tenant_id) if p["status"] == "TO_FILE"]
    return {"count": len(due), "late": sum(1 for p in due if p["late"])}


async def remind(db: AsyncSession, tenant_id: str) -> int:
    """The RTI cell hears once when a quarter or year has ended, and once more if its return is late."""
    from .tickets import nodal_officers
    n = 0
    due = [p for p in await _listing(db, tenant_id) if p["status"] == "TO_FILE"]
    for who in (await nodal_officers(db, tenant_id))[:1] if due else []:
        for p in due:
            text = f"The RTI return for {p['label']} " + (f"was due by {p['dueOn']:%d %b %Y}" if p["late"] else f"can be filed now, by {p['dueOn']:%d %b %Y}")
            if await notify(db, tenant_id, recipient=who, template="RTI_RETURN", channel="IN_APP", message_en=text,
                            dedupe_key=f"rti-return-{p['period']}-{'late' if p['late'] else 'due'}"):
                n += 1
    return n

"""One purchase, from the need to the approval (SRS INV-FR-005): the route the rules propose and why, offers side by side, the committee's minutes, and a
warning when a purchase looks split to stay under a limit."""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.inv_calc import ZERO, money, qty, route_for, with_gst
from app.core.module_kit import bad_request, commas, conflict, counted, day_text, dumps, loads, local_day, not_found, page, paginate, today, utcnow
from app.db.inv_buy_models import InvOrder, InvPurchase, InvPurchaseLine, InvQuote, InvQuoteLine
from app.db.inv_models import InvItem, InvRequest, InvRequestLine
from app.db.session import get_read_db, get_write_db
from app.schemas.inv import ChooseIn, MinutesIn, PurchaseDecideIn, PurchaseIn, QuoteIn, ReasonIn, RouteIn

from .common import ADMIN, COMMISSIONER, InvContext, audit, forbidden, get_setting, history, inv_context, items_of, keep_papers, load_item, load_store, new_doc_no, note, papers_of, people, stores_of, tell
from .finance import accounts_for, books, budget_on, fund_and_function, is_on
from .items import unit_cost
from .suppliers import need_vendor, one_contractor, record_of, vendors_of

router = APIRouter()
STATES = {"DRAFT": "Being prepared", "ASKED": "Waiting for approval", "APPROVED": "Approved, to be ordered", "ORDERED": "Ordered", "REFUSED": "Refused", "CANCELLED": "Called off"}
BY_CONTRACT = "system"  # the offer a rate contract makes by itself


async def load_purchase(db: AsyncSession, ctx: InvContext, no: str, lock: bool = False) -> InvPurchase:
    stmt = select(InvPurchase).where(InvPurchase.tenant_id == ctx.tenant_id, InvPurchase.purchase_no == no.strip().upper())
    pr = await db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)
    if pr is None:
        raise not_found(f"Purchase {no} was not found.")
    return pr


async def lines_of(db: AsyncSession, pr: InvPurchase) -> List[InvPurchaseLine]:
    return list((await db.execute(select(InvPurchaseLine).where(InvPurchaseLine.purchase_id == pr.id).order_by(InvPurchaseLine.line_no))).scalars().all())


async def quotes_of(db: AsyncSession, pr: InvPurchase) -> List[InvQuote]:
    """The lowest first; those that do not meet what was asked for come last."""
    rows = (await db.execute(select(InvQuote).where(InvQuote.purchase_id == pr.id).execution_options(populate_existing=True))).scalars().all()
    return sorted(rows, key=lambda q: (not q.accepted, q.total, q.added_at))


def rule_of(rules: Sequence[Dict], code: Optional[str]) -> Dict[str, Any]:
    return next((r for r in rules if r["code"] == code), {"code": code, "name": code or "", "quotes": 0, "minutes": False, "why": ""})


# ---- the route ----------------------------------------------------------------------------------------------------------

async def split_with(db: AsyncSession, ctx: InvContext, pr: InvPurchase, lines: Sequence[InvPurchaseLine], value: Decimal, buying: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Recent purchases of the same items that, taken together with this one, would have needed a stricter route."""
    P, X, rules = InvPurchase, InvPurchaseLine, buying["rules"]
    since = utcnow() - datetime.timedelta(days=buying["splitDays"])
    rows = (await db.execute(select(P, X).join(X, X.purchase_id == P.id).where(P.tenant_id == ctx.tenant_id, P.id != pr.id, P.state.notin_(("REFUSED", "CANCELLED")), P.route != "CONTRACT", P.asked_at >= since,
                                                                              X.item_id.in_([x.item_id for x in lines])).order_by(P.asked_at))).all()
    by: Dict[str, Tuple[InvPurchase, Decimal]] = {}
    for p, x in rows:
        by[p.id] = (p, by.get(p.id, (p, ZERO))[1] + money(x.quantity * x.est_rate))
    together = value + sum((v for _, v in by.values()), ZERO)
    alone, joined = route_for(rules, value, pr.on_gem), route_for(rules, together, pr.on_gem)
    if not by or not joined or not alone or joined["code"] == alone["code"]:
        return []
    return [{"purchaseNo": p.purchase_no, "title": p.title, "on": local_day(p.asked_at), "value": v, "state": p.state} for p, v in by.values()] + [{"total": together, "route": joined["name"]}]


async def refresh(db: AsyncSession, ctx: InvContext, pr: InvPurchase) -> None:
    """Works the route out again after anything it depends on has changed. An officer's own choice of route stays."""
    await db.flush()
    lines, buying = await lines_of(db, pr), await get_setting(db, ctx.tenant_id, "buying")
    pr.est_value = sum((money(x.quantity * x.est_rate) for x in lines), ZERO)
    wanted = {x.item_id: x.quantity for x in lines}
    contract = await one_contractor(db, ctx.tenant_id, wanted)
    own = await db.scalar(select(InvQuote).where(InvQuote.purchase_id == pr.id, InvQuote.added_by == BY_CONTRACT))
    if own is not None:
        pr.quote_id = None if pr.quote_id == own.id else pr.quote_id
        await db.execute(delete(InvQuoteLine).where(InvQuoteLine.quote_id == own.id))
        await db.delete(own)
        await db.flush()
    if contract:
        v, by_item = contract
        q = await _add_quote(db, ctx, pr, lines, {x.line_no: (by_item[x.item_id].rate, by_item[x.item_id].gst_percent) for x in lines}, vendor_id=v.id, vendor_name=v.name, quoted_on=today(), added_by=BY_CONTRACT,
                             valid_until=min(c.valid_to for c in by_item.values()), delivery_days=max(c.delivery_days for c in by_item.values()), reference="Contract " + ", ".join(sorted({c.contract_no for c in by_item.values()}))[:70])
        pr.quote_id = pr.quote_id or q.id
    chosen = await db.scalar(select(InvQuote).where(InvQuote.id == (pr.quote_id or "")))
    pr.value = chosen.total if chosen is not None else None
    # the larger of the estimate and the price: a low estimate must not make the route easier
    basis = max(pr.est_value, pr.value or ZERO)
    was, rule = pr.proposed_route, route_for(buying["rules"], basis, pr.on_gem, bool(contract)) or buying["rules"][-1]
    if pr.route in (was, None, "") or pr.route == rule["code"]:
        pr.route, pr.route_reason = rule["code"], None
    pr.proposed_route = rule["code"]
    split = [] if pr.route == "CONTRACT" else await split_with(db, ctx, pr, lines, basis, buying)
    pr.split_json = dumps(split) if split else None
    if not split:
        pr.split_reason = None
    limit = Decimal(str((await get_setting(db, ctx.tenant_id, "approvals"))["purchaseOfficerUpTo"]))
    pr.needs = "COMMISSIONER" if basis > limit or split or pr.route != pr.proposed_route else "OFFICER"
    await db.flush()


async def money_there(db: AsyncSession, ctx: InvContext, items: Sequence[InvItem], value: Decimal) -> Optional[Dict[str, Any]]:
    """The budget the order will be set aside from. None when Finance is not connected."""
    if not await is_on(db, ctx) or not items:
        return None
    stock, _ = await accounts_for(db, ctx, items[0].category)
    fund, function = await fund_and_function(db, ctx)
    if not (stock and fund and function):
        return {"problem": "Name the stock account, fund and function in Stores, Settings, Finance accounts first."}
    found = await budget_on(db, ctx, fund, stock, function)
    if found is None:
        return {"problem": "Finance has no financial year open for today."}
    return {**found, "wanted": value, "short": max(value - found["free"], ZERO), "fundId": fund.id, "headId": stock.id, "functionId": function.id}


async def one_account(db: AsyncSession, ctx: InvContext, items: Sequence[InvItem]) -> None:
    """An order is set aside on one line of the budget, so everything on it is charged to the same account."""
    seen: Dict[Optional[str], str] = {}
    for i in items:
        stock, _ = await accounts_for(db, ctx, i.category)
        seen.setdefault(stock.id if stock else None, i.name)
    if len(seen) > 1:
        a, b = list(seen.values())[:2]
        raise bad_request(f"{a} and {b} are charged to different accounts in Finance. Buy them separately.")


def good_quotes(quotes: Sequence[InvQuote], makers: bool) -> int:
    """Offers from different suppliers, or from different makers on GeM."""
    return len({((q.maker or q.vendor_name) if makers else q.vendor_name).strip().lower() for q in quotes if q.accepted})


async def still_needed(db: AsyncSession, ctx: InvContext, pr: InvPurchase, quotes: Sequence[InvQuote], buying: Dict[str, Any], budget: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """What has to be done before it can go for approval: `where` is the part of the page that does it."""
    rule, out = rule_of(buying["rules"], pr.route), []
    chosen = next((q for q in quotes if q.id == pr.quote_id), None)
    n = good_quotes(quotes, bool(rule.get("gem")))
    if pr.route != pr.proposed_route and not pr.route_reason:
        out.append({"where": "route", "text": "Say why this route is taken and not the one the rules propose."})
    if rule.get("tender") and not pr.reference:
        out.append({"where": "route", "text": "Give the number of the tender or bid."})
    if not any(q.accepted for q in quotes):
        out.append({"where": "offers", "text": "Add the supplier’s offer." if rule["quotes"] < 2 else f"Add the offers. This route compares at least {rule['quotes']}."})
    elif n < rule["quotes"] and not pr.few_quotes_reason:
        what = "makers" if rule.get("gem") else "suppliers"
        out.append({"where": "offers", "text": f"This route compares at least {rule['quotes']} {what} and there {'is' if n == 1 else 'are'} {n}. Add more, or say why there are fewer."})
    if chosen is None:
        if any(q.accepted for q in quotes):
            out.append({"where": "offers", "text": "Choose the offer to take."})
    elif chosen.valid_until and chosen.valid_until < today():
        out.append({"where": "offers", "text": f"The offer of {chosen.vendor_name} ran out on {day_text(chosen.valid_until)}. Ask for a new one."})
    if rule.get("minutes") and not pr.minutes_on:
        out.append({"where": "minutes", "text": "Record what the purchase committee decided."})
    if pr.split_json and not pr.split_reason:
        out.append({"where": "split", "text": "The same items were bought a short time ago. Say why this is a separate purchase."})
    if budget and budget.get("problem"):
        out.append({"where": "budget", "text": budget["problem"]})
    return out


# ---- making one ---------------------------------------------------------------------------------------------------------

async def _put_lines(db: AsyncSession, ctx: InvContext, pr: InvPurchase, p: PurchaseIn) -> None:
    items = [await load_item(db, ctx, x.item) for x in p.lines]
    if len({i.id for i in items}) < len(items):
        raise bad_request("Each item can be there once. Add the quantities together.")
    closed = next((i for i in items if not i.is_active), None)
    if closed:
        raise bad_request(f"{closed.name} is no longer kept.")
    await one_account(db, ctx, items)
    for n, (x, i) in enumerate(zip(p.lines, items), start=1):
        db.add(InvPurchaseLine(tenant_id=ctx.tenant_id, purchase_id=pr.id, line_no=n, item_id=i.id, quantity=qty(x.quantity), est_rate=money(i.rate) or unit_cost(i), spec=x.spec))
        left = qty(x.quantity)
        for line, r in (await db.execute(select(InvRequestLine, InvRequest).join(InvRequest, InvRequest.id == InvRequestLine.request_id)
                                         .where(InvRequest.tenant_id == ctx.tenant_id, InvRequest.state.in_(("WAITING", "PART")), InvRequestLine.item_id == i.id, InvRequestLine.to_buy > 0,
                                                InvRequestLine.purchase_no.is_(None)).order_by(InvRequest.urgent.desc(), InvRequest.needed_by))).all():
            if left <= 0:
                break
            left -= line.to_buy
            line.purchase_no = pr.purchase_no
            note(db, ctx, "REQUEST", r.request_no, f"{i.name} is being bought, {pr.purchase_no}")
    await db.flush()


async def free_requests(db: AsyncSession, ctx: InvContext, purchase_no: str) -> None:
    """Requests that counted on this purchase wait for another."""
    for x in (await db.execute(select(InvRequestLine).where(InvRequestLine.tenant_id == ctx.tenant_id, InvRequestLine.purchase_no == purchase_no, InvRequestLine.to_buy > 0))).scalars().all():
        x.purchase_no = None


async def open_purchase(db: AsyncSession, ctx: InvContext, p: PurchaseIn) -> InvPurchase:
    if p.needed_by < today():
        raise bad_request("The day it is needed has passed.")
    store = await load_store(db, ctx, p.store)
    pr = InvPurchase(tenant_id=ctx.tenant_id, purchase_no=await new_doc_no(db, ctx.tenant_id, "PUR"), title=p.title, reason=p.reason, store_id=store.id, needed_by=p.needed_by, on_gem=p.on_gem, route="", asked_by=ctx.username,
                     asked_at=utcnow())
    db.add(pr)
    await db.flush()
    await _put_lines(db, ctx, pr, p)
    await refresh(db, ctx, pr)
    audit(db, ctx, "PURCHASE_STARTED", "purchase", pr.purchase_no, None, {"title": p.title, "items": len(p.lines), "value": pr.est_value})
    note(db, ctx, "PURCHASE", pr.purchase_no, f"Started: {counted(len(p.lines), 'item')}, about ₹{commas(pr.est_value)}")
    return pr


def _open(pr: InvPurchase) -> None:
    if pr.state != "DRAFT":
        raise conflict(f"{pr.purchase_no} is {STATES[pr.state].lower()}, so it cannot be changed.")


async def _add_quote(db: AsyncSession, ctx: InvContext, pr: InvPurchase, lines: Sequence[InvPurchaseLine], rates: Dict[int, Tuple[Decimal, Decimal]], *, added_by: Optional[str] = None, **values) -> InvQuote:
    q = InvQuote(tenant_id=ctx.tenant_id, purchase_id=pr.id, total=sum((with_gst(*rates[x.line_no], x.quantity) for x in lines), ZERO), added_by=added_by or ctx.username, **values)
    db.add(q)
    await db.flush()
    for x in lines:
        db.add(InvQuoteLine(tenant_id=ctx.tenant_id, quote_id=q.id, purchase_line_id=x.id, rate=rates[x.line_no][0], gst_percent=rates[x.line_no][1]))
    await db.flush()
    return q


async def add_offer(db: AsyncSession, ctx: InvContext, pr: InvPurchase, p: QuoteIn) -> InvQuote:
    _open(pr)
    lines = await lines_of(db, pr)
    if sorted(x.line_no for x in p.lines) != [x.line_no for x in lines]:
        raise bad_request("Give a price for every item. An offer for part of the list cannot be compared with the others.")
    if p.quoted_on > today():
        raise bad_request("The offer cannot be dated after today.")
    v = await need_vendor(db, ctx, p.vendor_id) if p.vendor_id else None
    name = v.name if v else p.vendor_name
    if any(q.vendor_name.strip().lower() == name.strip().lower() and (q.maker or "").lower() == (p.maker or "").lower() for q in await quotes_of(db, pr)):
        raise conflict(f"There is an offer from {name} already. Take it out first if they sent a new one.")
    if p.file:
        from .uploads import need_file
        need_file(ctx.tenant_id, p.file)
    q = await _add_quote(db, ctx, pr, lines, {x.line_no: (x.rate, x.gst_percent) for x in p.lines}, vendor_id=v.id if v else None, vendor_name=name, maker=p.maker, reference=p.reference, quoted_on=p.quoted_on,
                         valid_until=p.valid_until, delivery_days=p.delivery_days, accepted=p.accepted, refusal=None if p.accepted else p.refusal, file_ref=p.file)
    audit(db, ctx, "OFFER_ADDED", "purchase", pr.purchase_no, None, {"vendor": name, "total": q.total})
    note(db, ctx, "PURCHASE", pr.purchase_no, f"Offer of {name}: ₹{commas(q.total)}" + ("" if p.accepted else f". Set aside: {p.refusal}"))
    await refresh(db, ctx, pr)
    return q


async def choose_offer(db: AsyncSession, ctx: InvContext, pr: InvPurchase, p: ChooseIn) -> InvQuote:
    _open(pr)
    quotes = await quotes_of(db, pr)
    q = next((x for x in quotes if x.id == p.quote_id), None)
    if q is None or not q.accepted:
        raise bad_request("Choose one of the offers that meet what was asked for.")
    if q.total > min(x.total for x in quotes if x.accepted) and len(p.reason or "") < 10:
        raise bad_request("This is not the lowest offer. Say why it is the better one.")
    pr.quote_id, pr.choice_reason = q.id, p.reason if q.total > min(x.total for x in quotes if x.accepted) else None
    audit(db, ctx, "OFFER_CHOSEN", "purchase", pr.purchase_no, None, {"vendor": q.vendor_name, "total": q.total, "reason": pr.choice_reason})
    note(db, ctx, "PURCHASE", pr.purchase_no, f"Chose the offer of {q.vendor_name}" + (f": {pr.choice_reason}" if pr.choice_reason else ", the lowest" if len([x for x in quotes if x.accepted]) > 1 else ""))
    await refresh(db, ctx, pr)
    return q


async def record_minutes(db: AsyncSession, ctx: InvContext, pr: InvPurchase, p: MinutesIn) -> None:
    _open(pr)
    least = (await get_setting(db, ctx.tenant_id, "buying"))["committeeMembers"]
    if p.met_on > today():
        raise bad_request("The committee cannot have met after today.")
    if len({m.name.lower() for m in p.members}) < least:
        raise bad_request(f"The purchase committee has at least {least} members. Name those who were there.")
    pr.minutes_on, pr.minutes_text, pr.members_json = p.met_on, p.text, dumps([m.model_dump() for m in p.members])
    keep_papers(db, ctx, "PURCHASE", pr.purchase_no, p.papers, "Committee minutes")
    audit(db, ctx, "MINUTES_KEPT", "purchase", pr.purchase_no, None, {"metOn": p.met_on, "members": len(p.members)})
    note(db, ctx, "PURCHASE", pr.purchase_no, f"The purchase committee met on {day_text(p.met_on)}")
    await db.flush()


async def set_route(db: AsyncSession, ctx: InvContext, pr: InvPurchase, p: RouteIn) -> None:
    _open(pr)
    rules = (await get_setting(db, ctx.tenant_id, "buying"))["rules"]
    if p.route not in {r["code"] for r in rules}:
        raise bad_request("Choose the route from the list.")
    if p.route == "CONTRACT" and pr.proposed_route != "CONTRACT":
        raise bad_request("No supplier’s rate contract covers every item on the list.")
    if p.route != pr.proposed_route and len(p.reason or "") < 10:
        raise bad_request("The rules propose another route. Say why this one is taken.")
    if p.route != pr.route:
        audit(db, ctx, "ROUTE_SET", "purchase", pr.purchase_no, {"route": pr.route}, {"route": rule_of(rules, p.route)["name"], "reason": p.reason})
        note(db, ctx, "PURCHASE", pr.purchase_no, f"Route: {rule_of(rules, p.route)['name']}" + (f". {p.reason}" if p.route != pr.proposed_route else ", as the rules propose"))
    pr.route, pr.route_reason = p.route, p.reason if p.route != pr.proposed_route else None
    pr.reference, pr.split_reason, pr.few_quotes_reason = p.reference, p.split_reason, p.few_quotes_reason
    await refresh(db, ctx, pr)


async def send_purchase(db: AsyncSession, ctx: InvContext, pr: InvPurchase) -> None:
    _open(pr)
    await refresh(db, ctx, pr)
    items = await items_of(db, ctx.tenant_id, [x.item_id for x in await lines_of(db, pr)])
    budget = await money_there(db, ctx, list(items.values()), pr.value or pr.est_value)
    missing = await still_needed(db, ctx, pr, await quotes_of(db, pr), await get_setting(db, ctx.tenant_id, "buying"), budget)
    if missing:
        raise bad_request(missing[0]["text"])
    if budget and budget["short"] > 0:
        pr.needs = "COMMISSIONER"
    pr.state, pr.sent_at, pr.asked_by = "ASKED", utcnow(), ctx.username
    audit(db, ctx, "PURCHASE_SENT", "purchase", pr.purchase_no, None, {"value": pr.value})
    note(db, ctx, "PURCHASE", pr.purchase_no, f"Sent to {'the Commissioner' if pr.needs == 'COMMISSIONER' else 'another stores officer'} for approval, ₹{commas(pr.value)}")
    await db.flush()


def may_decide(ctx: InvContext, pr: InvPurchase) -> bool:
    return pr.state == "ASKED" and pr.asked_by != ctx.username and ctx.can("buy.approve") and (pr.needs != "COMMISSIONER" or bool(ctx.roles & (COMMISSIONER | ADMIN)))


async def decide_purchase(db: AsyncSession, ctx: InvContext, pr: InvPurchase, p: PurchaseDecideIn) -> None:
    ctx.not_own(pr.asked_by, "prepared this purchase")
    if pr.state != "ASKED":
        raise conflict(f"{pr.purchase_no} is {STATES[pr.state].lower()}.")
    if not may_decide(ctx, pr):
        raise forbidden("The Commissioner decides on this purchase.")
    if p.approve:
        items = await items_of(db, ctx.tenant_id, [x.item_id for x in await lines_of(db, pr)])
        budget = await money_there(db, ctx, list(items.values()), pr.value)
        if budget and budget.get("problem"):
            raise bad_request(budget["problem"])
        if budget and budget["short"] > 0:
            from app.api.v1.fin.budget import enforce
            theirs = books(ctx)
            theirs.roles |= ctx.roles & (COMMISSIONER | ADMIN)
            await enforce(db, theirs, {(budget["fundId"], budget["headId"], budget["functionId"]): pr.value}, p.over_budget_reason, deciding=True)
            pr.over_budget_reason = p.over_budget_reason
    pr.state = "APPROVED" if p.approve else "DRAFT" if p.send_back else "REFUSED"
    pr.decided_by, pr.decided_at, pr.decide_note = ctx.username, utcnow(), p.note
    if pr.state == "REFUSED":
        await free_requests(db, ctx, pr.purchase_no)
    said = "Approved" if p.approve else f"Sent back: {p.note}" if p.send_back else f"Refused: {p.note}"
    audit(db, ctx, "PURCHASE_DECIDED", "purchase", pr.purchase_no, None, {"approve": p.approve, "sendBack": p.send_back, "note": p.note})
    note(db, ctx, "PURCHASE", pr.purchase_no, said)
    await tell(db, ctx.tenant_id, pr.asked_by, f"{pr.purchase_no}, {pr.title}: {said}", ref=("PURCHASE", pr.purchase_no))
    await db.flush()


async def cancel_purchase(db: AsyncSession, ctx: InvContext, pr: InvPurchase, reason: str) -> None:
    if pr.state not in ("DRAFT", "ASKED", "APPROVED"):
        raise conflict(f"{pr.purchase_no} is {STATES[pr.state].lower()}.")
    pr.state, pr.decide_note = "CANCELLED", reason
    await free_requests(db, ctx, pr.purchase_no)
    audit(db, ctx, "PURCHASE_CANCELLED", "purchase", pr.purchase_no, None, {"reason": reason})
    note(db, ctx, "PURCHASE", pr.purchase_no, f"Called off: {reason}")


# ---- what the pages read ------------------------------------------------------------------------------------------------

def _view(ctx: InvContext, view: str) -> List[Any]:
    P = InvPurchase
    level = [] if ctx.roles & (COMMISSIONER | ADMIN) else [P.needs != "COMMISSIONER"]
    return {"open": [P.state.in_(("DRAFT", "ASKED", "APPROVED"))], "decide": [P.state == "ASKED", P.asked_by != ctx.username, *level], "order": [P.state == "APPROVED"], "ordered": [P.state == "ORDERED"], "all": []}.get(view, [])


@router.get("/purchases")
async def list_purchases(search: Optional[str] = Query(None), view: str = Query("open"), route: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                         ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view")
    P, X = InvPurchase, InvPurchaseLine
    base = [P.tenant_id == ctx.tenant_id]
    stmt = select(P).where(*base, *_view(ctx, view))
    if route:
        stmt = stmt.where(P.route == route)
    if search and search.strip():
        like = f"%{search.strip()}%"
        with_item = select(X.purchase_id).join(InvItem, InvItem.id == X.item_id).where(X.tenant_id == ctx.tenant_id, or_(InvItem.code.ilike(like), InvItem.name.ilike(like)))
        stmt = stmt.where(or_(P.purchase_no.ilike(like), P.title.ilike(like), P.reference.ilike(like), P.id.in_(with_item)))
    rows, total = await paginate(db, stmt.order_by(P.asked_at.desc(), P.purchase_no.desc()), skip, limit)
    rows = [p for (p,) in rows]
    rules = (await get_setting(db, ctx.tenant_id, "buying"))["rules"]
    n = dict((await db.execute(select(X.purchase_id, func.count(X.id)).where(X.purchase_id.in_([p.id for p in rows] or [""])).group_by(X.purchase_id))).all())
    who = dict((await db.execute(select(InvQuote.id, InvQuote.vendor_name).where(InvQuote.id.in_([p.quote_id for p in rows if p.quote_id] or [""])))).all())
    counts = {v: await db.scalar(select(func.count(P.id)).where(*base, *_view(ctx, v))) or 0 for v in ("open", "decide", "order", "ordered", "all")}
    return {**page([{"purchaseNo": p.purchase_no, "title": p.title, "items": n.get(p.id, 0), "value": p.value or p.est_value, "estimated": p.value is None, "route": rule_of(rules, p.route)["name"], "vendorName": who.get(p.quote_id or ""),
                     "neededBy": p.needed_by, "late": p.state in ("DRAFT", "ASKED", "APPROVED") and p.needed_by < today(), "state": p.state, "stateText": STATES[p.state], "split": bool(p.split_json), "askedAt": p.asked_at}
                    for p in rows], total, skip, limit), "counts": counts, "routes": [{"value": r["code"], "text": r["name"]} for r in rules]}


@router.get("/purchases/{no}")
async def get_purchase(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("buy.view")
    pr, t = await load_purchase(db, ctx, no), ctx.tenant_id
    lines, quotes, buying = await lines_of(db, pr), await quotes_of(db, pr), await get_setting(db, t, "buying")
    items, stores = await items_of(db, t, [x.item_id for x in lines]), await stores_of(db, t)
    rates = (await db.execute(select(InvQuoteLine).where(InvQuoteLine.quote_id.in_([q.id for q in quotes] or [""])))).scalars().all()
    number = {x.id: x.line_no for x in lines}
    names = await people(db, [pr.asked_by, pr.decided_by])
    vendors = await vendors_of(db, t, [q.vendor_id for q in quotes])
    record = await record_of(db, t, list(vendors))
    lowest = min((q.total for q in quotes if q.accepted), default=None)
    budget = await money_there(db, ctx, list(items.values()), pr.value or pr.est_value) if pr.state in ("DRAFT", "ASKED", "APPROVED") else None
    rule = rule_of(buying["rules"], pr.route)
    missing = await still_needed(db, ctx, pr, quotes, buying, budget) if pr.state == "DRAFT" else []
    orders = (await db.execute(select(InvOrder.order_no, InvOrder.state).where(InvOrder.tenant_id == t, InvOrder.purchase_no == pr.purchase_no))).all()
    waits = (await db.execute(select(InvRequest.request_no, InvRequest.job_title, InvRequest.needed_by).join(InvRequestLine, InvRequestLine.request_id == InvRequest.id)
                              .where(InvRequestLine.tenant_id == t, InvRequestLine.purchase_no == pr.purchase_no).distinct().order_by(InvRequest.needed_by))).all()
    manage, drafting = ctx.can("buy.manage"), pr.state == "DRAFT"
    split = loads(pr.split_json, [])
    store = stores.get(pr.store_id)
    return {
        "purchaseNo": pr.purchase_no, "title": pr.title, "reason": pr.reason, "store": store.code if store else None, "storeName": store.name if store else None, "neededBy": pr.needed_by, "onGem": pr.on_gem,
        "estValue": pr.est_value, "value": pr.value, "state": pr.state, "stateText": STATES[pr.state], "needs": pr.needs, "askedBy": names.get(pr.asked_by), "askedAt": pr.asked_at, "sentAt": pr.sent_at,
        "decidedBy": names.get(pr.decided_by or ""), "decidedAt": pr.decided_at, "decideNote": pr.decide_note, "overBudgetReason": pr.over_budget_reason,
        "route": {"code": pr.route, "name": rule["name"], "why": rule["why"], "quotes": rule["quotes"], "minutes": rule["minutes"], "tender": bool(rule.get("tender")), "makers": bool(rule.get("gem")), "proposed": pr.proposed_route,
                  "proposedName": rule_of(buying["rules"], pr.proposed_route)["name"], "proposedWhy": rule_of(buying["rules"], pr.proposed_route)["why"], "reason": pr.route_reason, "reference": pr.reference, "basis": buying["basis"],
                  "splitReason": pr.split_reason, "fewQuotesReason": pr.few_quotes_reason},
        "routes": [{"value": r["code"], "text": r["name"], "why": r["why"]} for r in buying["rules"] if r["code"] != "CONTRACT" or pr.proposed_route == "CONTRACT"],
        "split": {"days": buying["splitDays"], "with": [{**x, "value": Decimal(str(x["value"]))} for x in split[:-1]], "total": Decimal(str(split[-1]["total"])), "route": split[-1]["route"]} if split else None,
        "lines": [{"lineNo": x.line_no, "code": items[x.item_id].code, "name": items[x.item_id].name, "unit": items[x.item_id].unit, "quantity": x.quantity, "spec": x.spec, "estRate": x.est_rate, "estValue": money(x.quantity * x.est_rate),
                   "gstPercent": items[x.item_id].gst_percent} for x in lines],
        "quotes": [{"id": q.id, "vendorId": q.vendor_id, "vendorName": q.vendor_name, "verified": bool(q.vendor_id and q.vendor_id in vendors and vendors[q.vendor_id].status == "ACTIVE"), "record": record.get(q.vendor_id or ""),
                    "maker": q.maker, "reference": q.reference, "quotedOn": q.quoted_on, "validUntil": q.valid_until, "deliveryDays": q.delivery_days, "accepted": q.accepted, "refusal": q.refusal, "total": q.total,
                    "over": q.total - lowest if q.accepted and lowest is not None else None, "lowest": q.accepted and q.total == lowest, "chosen": q.id == pr.quote_id, "file": q.file_ref, "byContract": q.added_by == BY_CONTRACT,
                    "lines": [{"lineNo": number[r.purchase_line_id], "rate": r.rate, "gstPercent": r.gst_percent, "withTax": with_gst(r.rate, r.gst_percent, 1)} for r in sorted((r for r in rates if r.quote_id == q.id), key=lambda r: number[r.purchase_line_id])]}
                   for q in quotes],
        "choiceReason": pr.choice_reason, "minutes": {"metOn": pr.minutes_on, "text": pr.minutes_text, "members": loads(pr.members_json, [])} if pr.minutes_on else None, "committeeMembers": buying["committeeMembers"],
        "budget": budget, "missing": missing, "orders": [{"orderNo": o, "state": s} for o, s in orders], "requests": [{"requestNo": r, "job": j, "neededBy": d} for r, j, d in waits],
        "papers": await papers_of(db, t, "PURCHASE", pr.purchase_no), "history": await history(db, t, "PURCHASE", pr.purchase_no), "terms": {"percentAWeek": buying["penaltyPercentAWeek"], "mostPercent": buying["penaltyMostPercent"]},
        "can": {"change": drafting and manage, "send": drafting and manage and not missing, "decide": may_decide(ctx, pr), "order": pr.state == "APPROVED" and manage, "cancel": pr.state in ("DRAFT", "ASKED", "APPROVED") and manage},
    }


# ---- what the pages send ------------------------------------------------------------------------------------------------

@router.post("/purchases", status_code=201)
async def start(p: PurchaseIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    pr = await open_purchase(db, ctx, p)
    await db.commit()
    rule = rule_of((await get_setting(db, ctx.tenant_id, "buying"))["rules"], pr.route)
    return {"purchaseNo": pr.purchase_no, "message": f"{pr.purchase_no} started. Route: {rule['name']}."}


@router.put("/purchases/{no}")
async def change(no: str, p: PurchaseIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    pr = await load_purchase(db, ctx, no, lock=True)
    _open(pr)
    old = await lines_of(db, pr)
    items = await items_of(db, ctx.tenant_id, [x.item_id for x in old])
    same = [(items[x.item_id].code, x.quantity) for x in old] == [(x.item.upper(), qty(x.quantity)) for x in p.lines]
    if not same and any(q.added_by != BY_CONTRACT for q in await quotes_of(db, pr)):
        raise conflict("The offers were made for the list as it is. Take them out before changing it.")
    if p.needed_by < today() and p.needed_by != pr.needed_by:
        raise bad_request("The day it is needed has passed.")
    store = await load_store(db, ctx, p.store)
    pr.title, pr.reason, pr.store_id, pr.needed_by, pr.on_gem = p.title, p.reason, store.id, p.needed_by, p.on_gem
    if same:
        for x, new in zip(old, p.lines):
            x.spec = new.spec
    else:
        await free_requests(db, ctx, pr.purchase_no)
        ids = [q.id for q in await quotes_of(db, pr)]
        await db.execute(delete(InvQuoteLine).where(InvQuoteLine.quote_id.in_(ids or [""])))
        await db.execute(delete(InvQuote).where(InvQuote.id.in_(ids or [""])))
        pr.quote_id = None
        await db.execute(delete(InvPurchaseLine).where(InvPurchaseLine.purchase_id == pr.id))
        await _put_lines(db, ctx, pr, p)
        note(db, ctx, "PURCHASE", pr.purchase_no, "The list was changed")
    await refresh(db, ctx, pr)
    await db.commit()
    return {"purchaseNo": pr.purchase_no, "message": "Saved."}


@router.put("/purchases/{no}/route")
async def change_route(no: str, p: RouteIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    await set_route(db, ctx, await load_purchase(db, ctx, no, lock=True), p)
    await db.commit()
    return {"message": "Saved."}


@router.post("/purchases/{no}/quotes", status_code=201)
async def offer(no: str, p: QuoteIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    q = await add_offer(db, ctx, await load_purchase(db, ctx, no, lock=True), p)
    await db.commit()
    return {"id": q.id, "total": q.total, "message": f"The offer of {q.vendor_name} is kept: ₹{commas(q.total)}."}


@router.delete("/purchases/{no}/quotes/{quote_id}")
async def take_out(no: str, quote_id: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    pr = await load_purchase(db, ctx, no, lock=True)
    _open(pr)
    q = next((x for x in await quotes_of(db, pr) if x.id == quote_id), None)
    if q is None:
        raise not_found("This offer was not found.")
    if q.added_by == BY_CONTRACT:
        raise bad_request("This price comes from the rate contract. End the contract if it no longer holds.")
    if pr.quote_id == q.id:
        pr.quote_id = pr.choice_reason = None
    await db.execute(delete(InvQuoteLine).where(InvQuoteLine.quote_id == q.id))
    await db.delete(q)
    audit(db, ctx, "OFFER_REMOVED", "purchase", pr.purchase_no, {"vendor": q.vendor_name, "total": q.total}, {"vendor": q.vendor_name})
    note(db, ctx, "PURCHASE", pr.purchase_no, f"Offer of {q.vendor_name} (₹{commas(q.total)}) taken out")
    await refresh(db, ctx, pr)
    await db.commit()
    return {"message": f"The offer of {q.vendor_name} is taken out."}


@router.post("/purchases/{no}/choose")
async def choose(no: str, p: ChooseIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    q = await choose_offer(db, ctx, await load_purchase(db, ctx, no, lock=True), p)
    await db.commit()
    return {"message": f"{q.vendor_name} is chosen, ₹{commas(q.total)}."}


@router.post("/purchases/{no}/minutes")
async def minutes(no: str, p: MinutesIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    await record_minutes(db, ctx, await load_purchase(db, ctx, no, lock=True), p)
    await db.commit()
    return {"message": "The minutes are kept with the purchase."}


@router.post("/purchases/{no}/send")
async def send(no: str, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    pr = await load_purchase(db, ctx, no, lock=True)
    await send_purchase(db, ctx, pr)
    await db.commit()
    return {"message": f"{pr.purchase_no} is with {'the Commissioner' if pr.needs == 'COMMISSIONER' else 'another stores officer, or the Commissioner,'} for approval."}


@router.post("/purchases/{no}/decide")
async def decide(no: str, p: PurchaseDecideIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.approve")
    pr = await load_purchase(db, ctx, no, lock=True)
    await decide_purchase(db, ctx, pr, p)
    await db.commit()
    return {"message": f"{pr.purchase_no} is {'approved. The order can go out now' if p.approve else 'sent back' if p.send_back else 'refused'}."}


@router.post("/purchases/{no}/cancel")
async def call_off(no: str, p: ReasonIn, ctx: InvContext = Depends(inv_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("buy.manage")
    pr = await load_purchase(db, ctx, no, lock=True)
    await cancel_purchase(db, ctx, pr, p.reason)
    await db.commit()
    return {"message": f"{pr.purchase_no} is called off."}

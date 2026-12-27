"""Building Permissions' money (SRS BPM-FR-009): which fees there are, what an application owes, and what a payment sets going. The book itself is shared."""
import json
from decimal import Decimal
from typing import Any, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.feebook import Bill, FeeBook, Part
from app.core.module_kit import not_found, utcnow
from app.core.ptx_calc import money
from app.core.tpl_calc import inr
from app.db.bpm_models import BpmApplication
from app.db.bpm_site_models import BpmChange, BpmDetail, BpmTreeCase
from app.db.bpm_work_models import BpmDayClose, BpmLedger, BpmReceipt, BpmRefund, BpmRemittance

from .more import loads, more_of, penalty_due
from .rules import FEE_CODES, _issue_permit, _stopped, add_event, also_due, appeal_until, next_number, save_setting, settings_of
from .site import unsigned

PARTS = {
    "PERMIT": Part("Building permit fee", "AH-BPM-1101"), "DEVELOPMENT": Part("Development charge", "AH-BPM-1102"), "BETTERMENT": Part("Betterment charge", "AH-BPM-1103"),
    "IMPACT": Part("City level impact fee", "AH-BPM-1104"), "OPEN_SPACE": Part("Open space charge", "AH-BPM-1105"), "SCRUTINY": Part("Scrutiny fee", "AH-BPM-1106"),
    "REGISTRATION": Part("Registration", "AH-BPM-1107"), "PENALTY": Part("Charge for building more than the plan", "AH-BPM-1201", penalty=True),
    "REVISION": Part("Fee for a revised plan", "AH-BPM-1108"), "EXTENSION": Part("Fee for more time", "AH-BPM-1109"), "TRANSFER": Part("Fee for a new owner on the permit", "AH-BPM-1110"),
    "GREEN_BACK": Part("Green rebate paid back", "AH-BPM-1111"),
    "TREE_DEPOSIT": Part("Deposit for new trees", "AH-BPM-3401"),  # held, and given back when the new trees have grown
    "LABOUR_CESS": Part("Labour welfare cess", "AH-BPM-3501"),  # never the city's money: it is owed to the welfare board
}


def fee_lines(a: BpmApplication) -> List[Tuple[str, Decimal]]:
    out = [(x.get("code") or FEE_CODES.get(x["en"], "PERMIT"), money(Decimal(str(x["amount"])))) for x in loads(a.fee_lines_json, [])]
    return [(c, v) for c, v in out if v > 0]


async def find(db: AsyncSession, tenant_id: str, no: str, lock: bool = False) -> BpmApplication:
    stmt = select(BpmApplication).where(BpmApplication.tenant_id == tenant_id, BpmApplication.app_no == no)
    a = await db.scalar(stmt.with_for_update() if lock else stmt)
    if a is None:
        raise not_found(f"{no} was not found.")
    return a


async def bill(db: AsyncSession, a: BpmApplication) -> Bill:
    lines: List[Tuple[str, Decimal]] = []
    if a.status == "FEE_DUE":
        lines = fee_lines(a)
    elif a.status not in ("REJECTED", "REVOKED"):
        x = (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no]
        owed = penalty_due(a, x)
        lines = ([("PENALTY", owed)] if owed > 0 else []) + also_due(x)
    return Bill(a.app_no, a.project_name, a.applicant_name, a.applicant_mobile, a.applicant_username, a.ward_no, lines)


async def paid(db: AsyncSession, ctx: Any, a: BpmApplication, receipt: Any) -> None:
    from .nocs import ask_departments
    from .people import after_permit
    x = (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no]
    if a.status != "FEE_DUE":
        parts = {c: Decimal(v) for c, v in loads(receipt.allocation_json, {}).items()}
        if "PENALTY" in parts:
            a.penalty_paid_at = utcnow()
            add_event(a, ctx.name, "PENALTY_PAID", f"Charge of {inr(parts['PENALTY'])} for building more than the plan paid, receipt {receipt.receipt_no}")
        await _also_paid(db, ctx, a, x, receipt)
        return
    if unsigned(x):
        raise HTTPException(status.HTTP_409_CONFLICT, "The owner has to sign the undertakings before the fee is paid.")
    if _stopped(a):
        raise HTTPException(status.HTTP_409_CONFLICT, "The city's plan changed after this was sent and no longer allows building here. Ask the town planning office before paying.")
    s = await settings_of(db, a.tenant_id)
    a.fee_paid_at, a.fee_ref = utcnow(), receipt.receipt_no
    add_event(a, ctx.name, "FEE_PAID", f"Fee of {inr(receipt.amount)} paid, receipt {receipt.receipt_no}")
    if a.route in ("EXEMPT", "INSTANT"):
        _issue_permit(a, s, await next_number(db, a.tenant_id, "permit"), "TS-bPASS (automatic)", a.tenant_id)
        word = "Registered" if a.route == "EXEMPT" else "Approved instantly on self-certification"
        add_event(a, "TS-bPASS (automatic)", "APPROVED", f"{word}; permit {a.permit_no}, valid until {a.valid_until:%d %b %Y}"
                  + (f". On the public list for objections for {s['objections']['days']} days" if a.route == "INSTANT" else ""))
        await after_permit(db, a, s)
    else:
        a.status = "SCRUTINY"
    await ask_departments(db, a, s)


async def _also_paid(db: AsyncSession, ctx: Any, a: BpmApplication, x: Any, receipt: Any) -> None:
    """What a payment that is not the first fee sets going: a change goes to the office, leave to fell is given, a rebate is settled."""
    from .changes import change_paid
    from .trees import deposit_paid
    parts = loads(receipt.allocation_json, {})
    for c in x.changes:
        if c.state == "FEE_DUE":
            await change_paid(db, ctx, a, c, receipt)
    for t in x.trees:
        if t.state == "DEPOSIT":
            await deposit_paid(db, ctx, a, t, receipt)
    if "GREEN_BACK" in parts:
        d = await db.get(BpmDetail, (a.tenant_id, a.app_no))
        d.green_json = json.dumps({**loads(d.green_json, {}), "backPaid": receipt.receipt_no})
        add_event(a, ctx.name, "GREEN_PAID", f"Green rebate of {inr(Decimal(parts['GREEN_BACK']))} paid back, receipt {receipt.receipt_no}")


def waiting(tenant_id: str, search: Optional[str]):
    A, C, T, D = BpmApplication, BpmChange, BpmTreeCase, BpmDetail
    also = A.app_no.in_(select(C.app_no).where(C.tenant_id == tenant_id, C.state == "FEE_DUE").union(select(T.app_no).where(T.tenant_id == tenant_id, T.state == "DEPOSIT"),
                                                                                                  select(D.app_no).where(D.tenant_id == tenant_id, D.green_json.contains('"back"'), ~D.green_json.contains('"backPaid"'))))
    unsigned_ = select(D.app_no).where(D.tenant_id == tenant_id, D.signed_at.is_(None))
    stmt = select(A).where(A.tenant_id == tenant_id, or_(and_(A.status == "FEE_DUE", A.app_no.notin_(unsigned_)), and_(A.penalty > 0, A.penalty_paid_at.is_(None), A.status.in_(("APPROVED", "CONSTRUCTION"))),
                                                         and_(also, A.status.notin_(("FEE_DUE", "REJECTED", "REVOKED")))))
    if search:
        like = f"%{search}%"
        stmt = stmt.where(or_(*[c.ilike(like) for c in (A.app_no, A.project_name, A.applicant_name, A.applicant_mobile, A.permit_no)]))
    return stmt.order_by(A.created_at.desc())


book = FeeBook("BPM", "Building Permissions", ledger=BpmLedger, receipt=BpmReceipt, day_close=BpmDayClose, remittance=BpmRemittance, refund=BpmRefund, parts=PARTS, find=find, bill=bill, paid=paid,
               waiting=waiting, number=next_number, settings=settings_of, save=save_setting)


async def refund_stop(db: AsyncSession, ctx: Any, r: BpmRefund) -> Optional[str]:
    if "TREE_DEPOSIT" in r.parts_json:  # nothing to do with a refusal
        return None
    x = (await more_of(db, r.tenant_id, [r.ref_no]))[r.ref_no]
    until = appeal_until(await find(db, r.tenant_id, r.ref_no), await settings_of(db, r.tenant_id), x)
    if until is not None:
        return f"The applicant can still appeal until {until:%d %b %Y}. Money given back before that day would end that right, unless they accept the decision."
    return "An appeal is waiting. Decide it first: if it is allowed, the money is needed again." if any(p.state == "FILED" for p in x.appeals) else None

book.refund_stop = refund_stop


async def impose_penalty(db: AsyncSession, a: BpmApplication, by: str, amount: Any, why: str) -> None:
    """A charge for building more than the plan, put in the books the day it is found. What was owed from before the books began goes in with it."""
    amount, x = money(amount), (await more_of(db, a.tenant_id, [a.app_no]))[a.app_no]
    b = await bill(db, a)
    if x.penalty_owed is None and penalty_due(a, x) > 0:
        await book.charge(db, a.tenant_id, by, b, "PENALTY", penalty_due(a, x), "Charge from before the books began")
    await book.charge(db, a.tenant_id, by, b, "PENALTY", amount, why)
    a.penalty, a.penalty_paid_at = float(money(a.penalty) + amount), None

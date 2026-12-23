"""
Changing an assessment outside an application: after an order, a show-cause decision, land given up for a road, a concession that
starts or ends. Each writes a new final assessment from the start of the billing period, revises bills already raised and sends the
owner an assessment notice, so nothing about the tax changes without a paper that can be checked.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ptx_calc import carry_limit, document_code, explain_change, money, period_share, periods_between
from app.db.ptx_models import PtxAssessment, PtxDemand, PtxLedger, PtxNotice, PtxParty, PtxProperty
from .assess import (
    apply_details, calculate, current_floors, new_assessment, property_details, raise_missing_demands, revise_raised_demands, set_floors,
    validate_details,
)
from .common import PtxContext, bad_request, dumps, emit_event, get_setting, loads, new_doc_no, notify, today


def actor_name(actor) -> str:
    return actor.username if isinstance(actor, PtxContext) else str(actor)


def day(d) -> str:
    """A date as it is written on the module's papers."""
    if isinstance(d, str):
        d = datetime.datetime.fromisoformat(d)
    return d.strftime("%d-%m-%Y")


async def owner_mobiles(db: AsyncSession, property_id: str) -> List[str]:
    rows = (await db.execute(select(PtxParty.mobile_number).where(PtxParty.property_id == property_id, PtxParty.role == "OWNER",
                                                                 PtxParty.is_current.is_(True), PtxParty.mobile_number.isnot(None)))).scalars().all()
    return list(dict.fromkeys(rows))


async def owner_names(db: AsyncSession, property_id: str) -> List[str]:
    return list((await db.execute(select(PtxParty.full_name).where(PtxParty.property_id == property_id, PtxParty.role == "OWNER",
                                                                   PtxParty.is_current.is_(True)))).scalars().all())


async def tell_owners(db: AsyncSession, prop: PtxProperty, template: str, key: str, ref_no: str, en: str, te: str) -> None:
    """One message to every current owner; the same event is never sent twice."""
    for i, mobile in enumerate(await owner_mobiles(db, prop.id) or [None]):
        await notify(db, prop.tenant_id, recipient=mobile, template=template, property_id=prop.id, ref_no=ref_no, dedupe_key=f"{key}:{i}",
                     message_en=f"GWMC Property Tax: {en}", message_te=f"జీడబ్ల్యూఎంసీ ఆస్తి పన్ను: {te}")


async def assessment_in_force(db: AsyncSession, property_id: str) -> Optional[PtxAssessment]:
    return await db.scalar(select(PtxAssessment).where(PtxAssessment.property_id == property_id, PtxAssessment.status == "FINAL")
                           .order_by(PtxAssessment.effective_from.desc(), PtxAssessment.created_at.desc()).limit(1))


async def revision_estimate(db: AsyncSession, prop: PtxProperty, annual_tax: Decimal, start: datetime.date) -> Decimal:
    """About how much more (or less) would be billed up to now if this were the yearly tax from `start`."""
    frequency = await get_setting(db, prop.tenant_id, "demand.frequency")
    total = Decimal("0.00")
    for period in periods_between(start, today(), frequency):
        d = await db.scalar(select(PtxDemand).where(PtxDemand.property_id == prop.id, PtxDemand.period == period))
        billed = Decimal("0")
        if d is not None:
            billed = Decimal(str(d.amount)) + Decimal(str(await db.scalar(select(func.coalesce(func.sum(PtxLedger.amount), 0)).where(
                PtxLedger.demand_id == d.id, PtxLedger.txn_type.in_(["DEMAND_REVISION", "ADJUSTMENT"]))) or 0))
        total += period_share(Decimal(str(annual_tax)), period) - billed
    return money(total)


async def reassess_now(db: AsyncSession, actor, prop: PtxProperty, kind: str, start: datetime.date, label: str, reason: str) -> PtxAssessment:
    """New final assessment from the register as it stands now, with its notice; bills from `start` are revised."""
    who = actor_name(actor)
    floors = await current_floors(db, prop.id) if prop.property_type != "VACANT_LAND" else []
    before = await assessment_in_force(db, prop.id)
    old_tax = Decimal(str(before.annual_tax)) if before else Decimal("0")
    calc = carry_limit(await calculate(db, prop.tenant_id, property_details(prop), floors, start), sheet_of(before))
    a = await new_assessment(db, who, prop, kind, calc, start, "FINAL")
    await revise_raised_demands(db, actor, prop, start, reason)
    await db.flush()
    await raise_missing_demands(db, actor, prop)
    n = PtxNotice(tenant_id=prop.tenant_id, notice_no=await new_doc_no(db, prop.tenant_id, "PAN", "notice"), notice_type="ASSESSMENT",
                  property_id=prop.id, ward_id=prop.ward_id, amount=a.annual_tax, verification_code="PENDING", issued_by=who,
                  content_json=dumps({"type": kind, "typeLabel": label, "reason": reason, "assessmentNo": a.assessment_no, "effectiveFrom": start,
                                      "annualTax": float(a.annual_tax), "previousAnnualTax": float(old_tax), "calculation": calc["sheet"], **comparison(before, calc["sheet"])}))
    db.add(n)
    await db.flush()
    n.verification_code = document_code("NOTICE", n.notice_no, n.amount or 0)
    a.notice_no = n.notice_no
    emit_event(db, prop.tenant_id, "assessment.approved", prop.id, {"upin": prop.upin, "assessmentNo": a.assessment_no, "kind": kind,
                                                                   "annualTax": float(a.annual_tax), "effectiveFrom": start.isoformat()})
    await tell_owners(db, prop, "TAX_CHANGED", f"revise:{a.id}", a.assessment_no,
                      f"the yearly tax of {prop.upin} is Rs {a.annual_tax} from {day(start)} (it was Rs {money(old_tax)}). {reason}.",
                      f"{prop.upin} వార్షిక పన్ను {day(start)} నుండి రూ. {a.annual_tax} (ఇంతకు ముందు రూ. {money(old_tax)}).")
    return a


async def apply_order(db: AsyncSession, ctx: PtxContext, prop: PtxProperty, start: datetime.date, kind: str, reason: str, payload,
                      application_id: Optional[str] = None) -> PtxAssessment:
    """An order corrects the assessment: register updated, new final assessment from the same date, earlier bills revised."""
    if prop.status != "ACTIVE":
        raise bad_request(f"{prop.upin} is {prop.status.lower()}; the correction must be made on its current number.")
    changes = payload.property.model_dump(by_alias=True, exclude_unset=True) if payload.property else {}
    changes.pop("wardId", None)
    merged = {**property_details(prop), **changes}
    floors: List[Dict] = [f.model_dump(by_alias=True) for f in payload.floors] if payload.floors else (
        await current_floors(db, prop.id) if prop.property_type != "VACANT_LAND" else [])
    await validate_details(db, ctx, merged, floors)
    calc = await calculate(db, ctx.tenant_id, merged, floors, start)
    await apply_details(db, ctx.username, prop, {k: v for k, v in merged.items() if k != "wardId"}, reason)
    if prop.property_type != "VACANT_LAND":
        await set_floors(db, ctx.username, prop, floors, start, reason)
    a = await new_assessment(db, ctx.username, prop, kind, calc, start, "FINAL", application_id)
    await revise_raised_demands(db, ctx, prop, start, reason)
    await db.flush()
    await raise_missing_demands(db, ctx, prop)
    emit_event(db, ctx.tenant_id, "assessment.approved", prop.id, {"upin": prop.upin, "assessmentNo": a.assessment_no, "kind": kind,
                                                                  "annualTax": float(a.annual_tax), "effectiveFrom": start.isoformat()})
    emit_event(db, ctx.tenant_id, "property.changed", prop.id, {"upin": prop.upin, "fields": ["floors", "assessment"]})
    return a


def comparison(before: Optional[PtxAssessment], sheet: Dict) -> Dict:
    """The earlier assessment beside the new one and what changed, for the notice (SRS PTX-FR-011)."""
    if before is None:
        return {}
    old = sheet_of(before)
    return {"previousAnnualTax": float(before.annual_tax), "previousCalculation": old, "changes": explain_change(old, sheet)}


def sheet_line(sheet: Dict, kind: str) -> Optional[Dict]:
    return next((line for line in (sheet or {}).get("lines", []) if line.get("kind") == kind), None)


def sheet_of(a: Optional[PtxAssessment]) -> Dict:
    return loads(a.calculation_json, {}) if a is not None else {}

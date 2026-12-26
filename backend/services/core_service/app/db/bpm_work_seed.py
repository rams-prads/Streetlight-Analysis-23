"""
Demo data for the second part of Building Permissions: receipts for the fees already paid, NOCs asked from departments, a shortfall, an appeal, an objection,
mortgages, a completion notice and a part certificate waiting, and one month's labour cess handed to Finance. Added once, to the applications of bpm_seed.py.
"""
import datetime
import json
import logging
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.bpm.money import book, fee_lines
from app.api.v1.bpm.nocs import ask_departments
from app.api.v1.bpm.rules import loads, next_number, settings_of, utcnow
from app.db.bpm_models import BpmApplication
from app.db.bpm_work_models import BpmAppeal, BpmCessItem, BpmCessRemit, BpmCompletion, BpmLedger, BpmMortgage, BpmNocRequest, BpmObjection, BpmShortfall

logger = logging.getLogger("urban-bpm")
DAY = datetime.timedelta(days=1)


def _note(a: BpmApplication, at: datetime.datetime, by: str, action: str, remark: str) -> None:
    events = loads(a.events_json, []) + [{"at": at.isoformat() + "Z", "by": by, "action": action, "remark": remark}]
    a.events_json = json.dumps(sorted(events, key=lambda e: e["at"]))


async def seed_bpm_work(db: AsyncSession, tenant: str, officer: str) -> None:
    if await db.scalar(select(BpmLedger.id).where(BpmLedger.tenant_id == tenant).limit(1)):
        return
    s, now = await settings_of(db, tenant), utcnow()
    apps = {a.project_name: a for a in (await db.execute(select(BpmApplication).where(BpmApplication.tenant_id == tenant).order_by(BpmApplication.created_at))).scalars().all()}
    for a in apps.values():
        if a.fee_paid_at is not None:
            await book.bring_in(db, a, fee_lines(a), a.fee_paid_at, a.fee_ref)
        if a.penalty and not a.penalty_paid_at:
            await book.charge(db, tenant, "system.seed", await book.bill(db, a), "PENALTY", Decimal(str(a.penalty)), "Roof level: built more than the plan")

    # departments asked on the day the fee was paid; what is already in stays in
    for a in apps.values():
        if a.status not in ("SCRUTINY", "INSPECTION", "APPROVED", "CONSTRUCTION") or a.fee_paid_at is None:
            continue
        before = a.events_json
        for r in await ask_departments(db, a, s):
            r.due_at, r.asked_at = a.fee_paid_at + (r.due_at - r.asked_at), a.fee_paid_at
        if a.events_json != before:
            added = loads(a.events_json, [])[-1]
            a.events_json = before
            _note(a, a.fee_paid_at + datetime.timedelta(minutes=1), added["by"], added["action"], added["remark"])
        a.updated_at = now

    def app(name: str):
        return apps.get(name)

    a = app("City Centre Mall")
    if a is not None and a.status == "SCRUTINY":
        items = ["Structural drawings signed by a licensed structural engineer", "Traffic impact study for a building of more than 20,000 sq m"]
        at = max(a.fee_paid_at + 3 * DAY, now - 4 * DAY)
        db.add(BpmShortfall(tenant_id=tenant, app_no=a.app_no, items_json=json.dumps([{"text": t} for t in items]), raised_by=officer, raised_at=at, reply_by=at + 15 * DAY, state="OPEN"))
        _note(a, at, officer, "SHORTFALL", f"Asked the applicant once for everything missing (2), reply by {at + 15 * DAY:%d %b %Y}. The 21 days stand still until then: " + "; ".join(items))

    a = app("Mulugu Road Workshop")
    if a is not None and a.status == "REJECTED":
        said = datetime.datetime.fromisoformat(next(e["at"] for e in loads(a.events_json, []) if e["action"] == "REJECTED").rstrip("Z"))
        at = min(said + 12 * DAY, now - DAY)
        no = f"{tenant}/BPA/{at:%Y}/{await next_number(db, tenant, 'appeal'):05d}"
        db.add(BpmAppeal(tenant_id=tenant, appeal_no=no, app_no=a.app_no, against="REJECTED", against_by="planner@gwmc.gov.in", against_at=said, filed_by=a.applicant_name, filed_at=at, due_at=at + 30 * DAY, state="FILED",
                         grounds="The compound wall was moved back by 2 m on 14 of the month and no longer touches the nala. A surveyor's sketch can be shown at the hearing."))
        _note(a, at, a.applicant_name, "APPEALED", f"Appeal {no} to the {s['appeal']['to']}, to be decided by {at + 30 * DAY:%d %b %Y}")

    a = app("Lakshmi Nilayam")
    if a is not None and a.status == "APPROVED" and now - a.approved_at < 20 * DAY:
        at, no = now - 2 * DAY, f"{tenant}/BPO/{now:%Y}/{await next_number(db, tenant, 'objection'):05d}"
        db.add(BpmObjection(tenant_id=tenant, objection_no=no, app_no=a.app_no, name="S. Rajeshwari", mobile="9000000188", filed_at=at, state="OPEN",
                            text="The side gap to my house is marked as 1.5 m on the board, but the trench is dug at less than one metre from my wall."))
        _note(a, at, "Public list", "OBJECTION", f"Objection {no} came in")

    async def mortgage(name: str, state: str, given: datetime.datetime, where: str) -> None:
        a = app(name)
        if a is None or a.route != "SINGLE_WINDOW":
            return
        needed = round(a.built_up_sqm * float(s["mortgage"]["pct"]) / 100, 1)
        m = BpmMortgage(tenant_id=tenant, app_no=a.app_no, needed_sqm=needed, area_sqm=needed, where_text=where, deed_no=f"{4200 + len(name)}/{given:%Y}", deed_date=given.date(), office="Sub-Registrar, Hanamkonda", state=state,
                        given_by=a.applicant_name, given_at=given)
        _note(a, given, a.applicant_name, "MORTGAGE", f"{needed:g} sq m ({where}) mortgaged to the city, deed {m.deed_no} of {given:%d %b %Y}")
        if state != "GIVEN":
            m.checked_by, m.checked_at = officer, given + DAY
            _note(a, m.checked_at, officer, "MORTGAGE_CHECKED", f"Mortgage deed {m.deed_no} is in order. Work can start")
        if state == "RELEASED":
            m.released_at, m.release_no = a.oc_issued_at, f"{tenant}/BMR/{a.oc_issued_at:%Y}/{await next_number(db, tenant, 'release'):05d}"
            _note(a, a.oc_issued_at, officer, "MORTGAGE_RELEASED", f"The {needed:g} sq m mortgaged to the city are free again, {m.release_no}")
        db.add(m)

    for name, state in (("Sri Sai Residency", "RELEASED"), ("Kakatiya Commercial Complex", "REGISTERED"), ("Sai Ganesh Apartments", "REGISTERED"), ("Prasad Clinic", "GIVEN")):
        a = app(name)
        if a is not None and a.approved_at is not None and (state != "RELEASED" or a.oc_issued_at):
            await mortgage(name, state, a.approved_at + 4 * DAY if state != "GIVEN" else now - 2 * DAY, "Two flats on the first floor" if "Residency" in name or "Apartments" in name else "Part of the first floor")

    a = app("Sai Ganesh Apartments")
    if a is not None and a.status == "CONSTRUCTION":
        at = now - 6 * DAY
        units = [{"floorNo": f, "name": f"{f if f else 'G'}0{i}", "use": "APARTMENT", "areaSqm": 178} for f in (0, 1) for i in (1, 2, 3, 4)]
        papers = [{"code": "DRAWINGS", "by": "Ar. S. Kavitha", "ref": "AB/2026/118", "file": None}, {"code": "STRUCTURE", "by": "Er. M. Praveen", "ref": "SS/2026/54", "file": None},
                  {"code": "LIFT", "by": "State lift inspectorate", "ref": "LFT/9921", "file": None}, {"code": "POWER", "by": "Er. M. Praveen", "ref": "DG/2026/31", "file": None}]
        db.add(BpmCompletion(tenant_id=tenant, app_no=a.app_no, kind="PART", part_name="Ground and first floors", units_json=json.dumps(units), papers_json=json.dumps(papers), declared_sqm=1424, height_m=a.height_m,
                             notice_by=a.applicant_name, notice_at=at, due_at=at + int(s["completion"]["days"]) * DAY, state="NOTICE"))
        _note(a, at, a.applicant_name, "COMPLETION_NOTICE", f"Ground and first floors is finished: 1424 sq m in 8 units. Certificate due by {at + 15 * DAY:%d %b %Y}")

    # labour cess of the older permits, handed over; the last two months' still waits
    old = [(a, dict(fee_lines(a)).get("LABOUR_CESS")) for a in apps.values() if a.fee_paid_at is not None and a.fee_paid_at < now - 60 * DAY and a.status != "REJECTED"]
    old = [(a, v) for a, v in old if v]
    if old:
        upto = (now - 60 * DAY).date()
        r = BpmCessRemit(tenant_id=tenant, remit_no=f"{tenant}/LWC/{now:%Y}/{await next_number(db, tenant, 'cess'):05d}", upto=upto, amount=sum(v for _, v in old), permits=len(old), created_by=officer, created_at=now - 30 * DAY)
        db.add(r)
        await db.flush()
        db.add_all([BpmCessItem(tenant_id=tenant, app_no=a.app_no, remit_id=r.id, amount=v) for a, v in old])
    late = (await db.execute(select(BpmNocRequest).where(BpmNocRequest.tenant_id == tenant, BpmNocRequest.state == "ASKED"))).scalars().all()
    await db.commit()
    logger.info("Building Permissions demo: money, %s NOC requests, notices and appeals added.", len(late))

"""
Trade Licences phase 4 sample data (development only), once: the routine inspection schedule of every high- and medium-risk
trade with its last visit; sample feeds from outside the city (power connections, street survey photos, complaints and online
listings) and the match that turns them, with Property Tax's records, into places that may be unlicensed; and last month's
drive with what it found, so this month's has something to follow. Every outside record is marked as a sample.
"""
import datetime
import logging
import random
from typing import Dict, List

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import dumps, today, utcnow
from app.core.trl_calc import add_months, checklist_for, month_end, place_key
from app.db.models import Ward
from app.db.trl_models import TrlDrive, TrlEstablishment, TrlInspection, TrlSignal, TrlSuspect, TrlTradeCategory

logger = logging.getLogger("urban-trl")

TENANT = "GWMC"
SYSTEM = "system"
OFFICER = "licensing.officer@gwmc.gov.in"

FINDING_NOTES = [
    "Extinguisher expired in August; told to refill it within a week.",
    "Goods stacked across the rear exit; owner moved them while I was there.",
    "Trading in about 150 sq ft more than the licence: the back room is now part of the shop.",
    "Loose wiring over the counter; electrician called.",
    "Waste bins uncovered at the back.",
]
COMPLAINTS = ["Shop working late with loud music", "Goods kept on the footpath", "Smell and waste on the road", "Generator running all night",
              "Customers' vehicles block the lane", "Smoke from the kitchen into the houses"]
PREFIX = ["Sri Sai", "Lakshmi", "Venkateswara", "Balaji", "Sri Rama", "Ganesh", "Durga", "New", "Royal", "Kakatiya", "Hanuman", "Sai Krishna"]


async def seed_phase4(db: AsyncSession) -> None:
    if await db.scalar(select(TrlInspection.id).where(TrlInspection.tenant_id == TENANT).limit(1)):
        return
    from app.api.v1.trl.common import get_setting
    from app.api.v1.trl.field import inspectors
    from app.api.v1.trl.unlicensed import run_match
    from app.db.trl_seed import TRADES, _road_names

    team = [u for u, _ in await inspectors(db, TENANT)]
    wards = (await db.execute(select(Ward).where(Ward.tenant_id == TENANT).order_by(Ward.ward_number))).scalars().all()
    if not team or not wards:
        return
    beat = {w.id: team[int(w.ward_number) % len(team)] for w in wards}
    settings = await get_setting(db, TENANT, "inspection")
    every = settings.get("everyMonths") or {}
    cats = {c.id: c for c in (await db.execute(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == TENANT))).scalars().all()}
    by_code = {c.code: c for c in cats.values()}
    now = today()
    rnd = random.Random(46044)

    # ---- the routine schedule: due this week for a handful, over the coming months for the rest, each with its last visit ----
    ests = (await db.execute(select(TrlEstablishment).where(TrlEstablishment.tenant_id == TENANT, TrlEstablishment.status == "IN_FORCE")
                             .order_by(TrlEstablishment.licence_no))).scalars().all()
    rows: List[Dict] = []
    soon = {"HIGH": 0, "MEDIUM": 0}
    stamp = utcnow()
    for est in ests:
        risk = cats[est.category_id].risk
        months = int(every.get(risk) or 0)
        if not months:
            continue
        if soon[risk] < (6 if risk == "HIGH" else 11) and est.first_year < now.year - 1:
            due = now + datetime.timedelta(days=(sum(soon.values()) % 9) - 2)  # a couple overdue, the rest this week
            soon[risk] += 1
        else:
            due = now + datetime.timedelta(days=rnd.randint(7, months * 30))
        who = beat[est.ward_id]
        last = add_months(due, -months)
        if last >= datetime.date(est.first_year, 4, 1) and last < now:
            questions = checklist_for(risk, [], settings)
            bad = rnd.random() < 0.12
            answers = [{"question": q, "ok": not (bad and i == len(questions) // 2)} for i, q in enumerate(questions)]
            rows.append(dict(id=_id(rnd), tenant_id=TENANT, kind="ROUTINE", establishment_id=est.id, ward_id=est.ward_id, risk=risk, due_on=last,
                             inspector=who, status="DONE", result="FINDINGS" if bad else "CLEAR", findings=1 if bad else 0,
                             answers_json=dumps(answers), note=rnd.choice(FINDING_NOTES) if bad else None, photos_json="[]", done_on=last,
                             done_at=datetime.datetime.combine(last, datetime.time(6 + rnd.randint(0, 5), rnd.randint(0, 59))),
                             created_by=SYSTEM, created_at=stamp, updated_at=stamp))
        rows.append(dict(id=_id(rnd), tenant_id=TENANT, kind="ROUTINE", establishment_id=est.id, ward_id=est.ward_id, risk=risk, due_on=due,
                         inspector=who, status="DUE", result=None, findings=0, answers_json="[]", note=None, photos_json="[]", done_on=None,
                         done_at=None, created_by=SYSTEM, created_at=stamp, updated_at=stamp))
    for start in range(0, len(rows), 1000):
        await db.execute(insert(TrlInspection), rows[start:start + 1000])

    # ---- sample outside records: 96 places, a fifth of them rooms or beds offered online ----
    shops = [t for t in TRADES if t[0] in by_code and t[0] not in ("hostel", "stay", "hall", "mill", "fuel", "lpg")]
    stays = [t for t in TRADES if t[0] in ("hostel", "stay") and t[0] in by_code]
    signals: List[Dict] = []
    used = set()

    def add_signal(source: str, ref: str, ward: Ward, door: str, road: str, seen: datetime.date, text: str, code: str = None, sign: str = None):
        signals.append(dict(id=_id(rnd), tenant_id=TENANT, source=source, ref=ref, place_key=place_key(ward.id, door, road), ward_id=ward.id,
                            door_no=door, road_name=road, property_upin=None, category_id=by_code[code].id if code else None, sign_text=sign,
                            text=text, seen_on=seen, sample=True, created_at=stamp))

    for i in range(96):
        stay = bool(stays) and rnd.random() < 0.18
        t = rnd.choice(stays if stay else shops)
        ward = rnd.choice(wards)
        road, _ = rnd.choice(_road_names(ward))
        door = f"{rnd.randint(1, 6)}-{rnd.randint(1, 12)}-{rnd.randint(1, 240)}"
        if (ward.id, door) in used:
            continue
        used.add((ward.id, door))
        x = rnd.random()
        n = 1 if x < 0.4 else 2 if x < 0.75 else 3 if x < 0.93 else 4
        on = {"ONLINE"} if stay else set()
        while len(on) < n:
            on.add(rnd.choice(["PROPERTY_TAX", "POWER", "PHOTO", "COMPLAINT"]))
        found = now - datetime.timedelta(days=rnd.randint(0, 29) if i < 23 else rnd.randint(31, 120))
        sign = f"{rnd.choice(PREFIX)} {rnd.choice(t[6])}"
        for k, source in enumerate(sorted(on)):
            seen = found - datetime.timedelta(days=0 if k == 0 else rnd.randint(1, 40))
            n_ref = 1000 + i * 7 + k
            if source == "PROPERTY_TAX":
                add_signal(source, f"SAMPLE-PT-{n_ref}", ward, door, road, seen,
                           f"The assessment for {door}, {road} records the use as {'residential, with rooms let out' if stay else 'a shop or office'}.")
            elif source == "POWER":
                add_signal(source, f"SAMPLE-EB-{n_ref}", ward, door, road, seen,
                           f"Commercial connection {rnd.randint(1100, 9900)}-{rnd.randint(1000, 9999)} since {seen - datetime.timedelta(days=rnd.randint(200, 900)):%b %Y}.")
            elif source == "PHOTO":
                add_signal(source, f"SAMPLE-PH-{n_ref}", ward, door, road, seen, f"Board reads “{sign}”.", t[0], sign)
            elif source == "COMPLAINT":
                add_signal(source, f"SAMPLE-GRV-{n_ref}", ward, door, road, seen,
                           f"Complaint GRV-{seen.year}-{rnd.randint(1000, 9999)}: “{rnd.choice(COMPLAINTS)}”.", t[0])
            else:
                add_signal(source, f"SAMPLE-WEB-{n_ref}", ward, door, road, seen,
                           f"{rnd.randint(2, 12)} {'beds' if t[0] == 'hostel' else 'rooms'} offered on a booking site.", t[0])
    # two outside records at real Property Tax properties used for trade, so the match joins them by door number
    from app.db.ptx_models import PtxProperty
    for upin, source, code, text in (("GWMC-P-00000002", "POWER", None, "Commercial connection 4417-2203 since Jun 2025."),
                                     ("GWMC-P-00000002", "PHOTO", "coaching", "Board reads “Kakatiya Academy”."),
                                     ("GWMC-P-00000004", "COMPLAINT", "tiffin", "Complaint GRV-2026-3318: “Cooking smoke into the houses behind”.")):
        prop = await db.scalar(select(PtxProperty).where(PtxProperty.tenant_id == TENANT, PtxProperty.upin == upin))
        ward = next((w for w in wards if prop is not None and w.id == prop.ward_id), None)
        if prop is None or ward is None or code and code not in by_code:
            continue
        add_signal(source, f"SAMPLE-{source}-{upin}", ward, prop.door_no, "", now - datetime.timedelta(days=45), text, code,
                   "Kakatiya Academy" if source == "PHOTO" else None)
    await db.execute(insert(TrlSignal), signals)
    await db.flush()
    await run_match(db, TENANT, SYSTEM)
    await db.flush()

    # ---- last month's drive: places visited, some found trading and told to apply, and a sample of low-risk licences ----
    last_month = (now.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)
    drive = TrlDrive(tenant_id=TENANT, drive_no=f"DR-{last_month:%Y-%m}", month=f"{last_month:%Y-%m}", status="SENT", due_on=month_end(last_month),
                     sample_size=12, sent_on=last_month + datetime.timedelta(days=2), sent_by=OFFICER, created_by=OFFICER)
    db.add(drive)
    await db.flush()
    cases = (await db.execute(select(TrlSuspect).where(TrlSuspect.tenant_id == TENANT, TrlSuspect.found_on < last_month)
                              .order_by(TrlSuspect.score.desc(), TrlSuspect.ref_no))).scalars().all()
    real = await db.scalar(select(TrlSuspect).where(TrlSuspect.tenant_id == TENANT, TrlSuspect.property_upin == "GWMC-P-00000002"))
    picked = ([real] if real is not None else []) + [c for c in cases if c is not real][:13]
    for k, s in enumerate(picked):
        done = min(drive.due_on, drive.sent_on + datetime.timedelta(days=3 + k * 2))
        trading = k % 2 == 0 or s is real
        if s is real:
            done = now - datetime.timedelta(days=6)  # told six days ago: still inside the first penalty step
        cat_id = s.category_id or by_code["kirana"].id
        v = TrlInspection(tenant_id=TENANT, kind="DRIVE_PLACE", suspect_id=s.id, drive_id=drive.id, ward_id=s.ward_id, risk="LOW", due_on=drive.due_on,
                          inspector=beat[s.ward_id], status="DONE", done_on=done, created_by=OFFICER,
                          done_at=datetime.datetime.combine(done, datetime.time(11, 20)), answers_json="[]", photos_json="[]")
        if trading:
            v.result, v.findings = "TRADING", 1
            s.status, s.category_id, s.notice_on, s.reply_by = "NOTICE", cat_id, done, done + datetime.timedelta(days=15)
            s.outcome = (f"Found trading as {cats[cat_id].name.lower()} on {done.day} {done:%b %Y}; told to apply by "
                         f"{(done + datetime.timedelta(days=15)).day} {(done + datetime.timedelta(days=15)):%b %Y}.")
        else:
            v.result, v.note = "NOT_A_TRADE", "A house; the board belongs to the shop next door."
            s.status, s.closed_on, s.outcome = "CLOSED", done, f"No trade at the place: {v.note}"
        s.drive_id = drive.id
        db.add(v)
    sample = [e for e in ests if cats[e.category_id].risk == "LOW"]
    for k, est in enumerate(random.Random(7).sample(sample, min(12, len(sample)))):
        done = drive.sent_on + datetime.timedelta(days=4 + k)
        bad = k in (3, 8)
        questions = checklist_for("LOW", [], settings)
        db.add(TrlInspection(tenant_id=TENANT, kind="DRIVE_SAMPLE", establishment_id=est.id, drive_id=drive.id, ward_id=est.ward_id, risk="LOW",
                             due_on=drive.due_on, inspector=beat[est.ward_id], status="DONE", result="FINDINGS" if bad else "CLEAR",
                             findings=1 if bad else 0, note="Licence not on display; owner put it up." if bad else None,
                             answers_json=dumps([{"question": q, "ok": not (bad and q == questions[-1])} for q in questions]), photos_json="[]",
                             done_on=done, done_at=datetime.datetime.combine(done, datetime.time(10, 5)), created_by=OFFICER))
    await db.commit()
    logger.info("Trade licence phase 4 sample data seeded: %s visits, %s outside records (development only).", len(rows), len(signals))


def _id(rnd: random.Random) -> str:
    import uuid
    return str(uuid.UUID(int=rnd.getrandbits(128), version=4))

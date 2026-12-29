"""
The papers the Street Vendors Act asks for beside the register (SRS TRL-FR-021, 023): counting a vendor in the street with a photo and the place, the person who may carry
on after them, renewing a certificate on its fee, the Town Vending Committee's members and meetings with the reasons for what it decided, the vendors' charter anyone can
read, and social audits followed until each finding is put right.
"""
import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today
from app.core.ptx_calc import document_code
from app.core.trl_calc import add_months, licence_year_of
from app.db.session import get_read_db, get_write_db
from app.db.trl_models import TrlCounter, TrlLedger, TrlReceipt, TrlTvcDecision, TrlTvcMember, TrlVendor, TrlVendZone
from app.db.trl_more_models import TrlSocialAudit, TrlTvcMeeting, TrlTvcReason, TrlVendCharter, TrlVendorFile, TrlVendorRenewal
from app.schemas.trl_more import CharterIn, CounterMoneyIn, FindingDoneIn, MeetingHeldIn, MeetingIn, MemberIn, NomineeIn, PassOnIn, SocialAuditIn, SurveyIn

from . import places, vend_geo
from .common import TrlContext, account_head, audit, get_setting, gst_on_fee, new_receipt_no, trl_context
from .uploads import ALLOWED_TYPES, STORAGE_DIR, store_upload, upload_exists

router = APIRouter()
RELATION = {"SPOUSE": "Husband or wife", "CHILD": "Son or daughter"}
ROLE = {"CHAIR": "Chair", "OFFICIAL": "Official", "VENDOR": "Vendors' member", "CIVIL": "Residents, traders and others"}


def _day(d: Optional[datetime.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else ""


# ------------------------------------------------------------------------------------------------
# A vendor's survey sheet, nominee and renewals
# ------------------------------------------------------------------------------------------------

async def _file(db: AsyncSession, v: TrlVendor) -> Optional[TrlVendorFile]:
    return await db.scalar(select(TrlVendorFile).where(TrlVendorFile.vendor_id == v.id))


async def renewal_of(db: AsyncSession, v: TrlVendor) -> Dict[str, Any]:
    """Whether this certificate can be renewed today, and what it costs."""
    from app.api.v1.uch.vendors import renewal_block
    s = await get_setting(db, v.tenant_id, "vending.renewal")
    if v.status != "CERTIFIED" or not v.valid_to:
        return {"canRenew": False, "reason": "There is no certificate in force to renew."}
    opens = v.valid_to - datetime.timedelta(days=int(s["opensDays"]))
    if today() < opens:
        return {"canRenew": False, "reason": f"Renewing opens on {_day(opens)}."}
    owing = await renewal_block(db, v.tenant_id, v.id)
    if owing:
        return {"canRenew": False, "reason": owing}
    fee = Decimal(str(s["fee"]))
    percent, gst = await gst_on_fee(db, v.tenant_id, "VENDING_RENEWAL", fee)
    years = int((await get_setting(db, v.tenant_id, "vending")).get("certificateYears") or 3)
    return {"canRenew": True, "fee": float(fee), "gst": float(gst), "gstPercent": float(percent), "total": float(fee + gst), "validTo": add_months(max(v.valid_to, today()), 12 * years)}


async def vendor_more(db: AsyncSession, v: TrlVendor) -> Dict[str, Any]:
    """What the vendor's page shows beside the register's row."""
    f = await _file(db, v)
    past = (await db.execute(select(TrlVendorRenewal).where(TrlVendorRenewal.vendor_id == v.id).order_by(TrlVendorRenewal.on_date.desc(), TrlVendorRenewal.id))).scalars().all()
    return {"survey": {"hasPhoto": bool(f.photo_ref), "place": f.place, "timing": f.timing, "sinceYear": f.since_year, "countedOn": f.counted_on} if f else None,
            "nominee": {"name": f.nominee_name, "relation": f.nominee_relation, "relationText": RELATION.get(f.nominee_relation or ""), "hasMobile": bool(f.nominee_mobile)} if f and f.nominee_name else None,
            "renewal": await renewal_of(db, v),
            "renewals": [{"on": r.on_date, "from": r.old_valid_to, "to": r.new_valid_to, "fee": float(r.fee), "receiptNo": r.receipt_no, "toNominee": r.to_nominee, "oldName": r.old_name, "note": r.note} for r in past]}


@router.post("/vending/photos", status_code=201)
async def upload_photo(file: UploadFile = File(...), ctx: TrlContext = Depends(trl_context)):
    ctx.require("vending.enforce")
    if (file.content_type or "").lower() == "application/pdf":
        raise bad_request("Take a photo of the vendor.")
    return await store_upload(ctx.tenant_id, file)


async def _survey_no(db: AsyncSession, tenant_id: str, year: int) -> str:
    """The next survey number, going on from the numbers of a survey loaded from outside."""
    from .vending import _new_ref
    name = f"vending-survey-{year}"
    counted = await db.scalar(select(func.count(TrlVendor.id)).where(TrlVendor.tenant_id == tenant_id, TrlVendor.survey_year == year)) or 0
    row = await db.scalar(select(TrlCounter).where(TrlCounter.tenant_id == tenant_id, TrlCounter.name == name).with_for_update())
    if row is None:
        db.add(TrlCounter(tenant_id=tenant_id, name=name, value=counted))
        await db.flush()
    while True:
        no = await _new_ref(db, tenant_id, "survey")
        if await db.scalar(select(TrlVendor.id).where(TrlVendor.tenant_id == tenant_id, TrlVendor.survey_no == no)) is None:
            return no


@router.post("/vending/survey", status_code=201)
async def count_vendor(payload: SurveyIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Counts a vendor where they stand. The zone is the one they are in, or the one chosen; they join its waiting list, last."""
    ctx.require("vending.enforce")
    from .vending import _zone
    if not upload_exists(ctx.tenant_id, payload.photo_ref):
        raise bad_request("The photo did not arrive. Take it again.")
    if not await places._inside_city(db, ctx.tenant_id, payload.longitude, payload.latitude):
        raise bad_request("This place is outside the city.")
    year = today().year
    if payload.mobile:
        same = await db.scalar(select(TrlVendor).where(TrlVendor.tenant_id == ctx.tenant_id, TrlVendor.mobile == payload.mobile, TrlVendor.survey_year == year, TrlVendor.status != "CANCELLED"))
        if same is not None:
            raise conflict(f"{same.name} is already counted with this mobile, number {same.survey_no}.")
    zone = await _zone(db, ctx.tenant_id, payload.zone) if payload.zone else None
    if zone is None:
        at = (await vend_geo.here(db, ctx.tenant_id, payload.longitude, payload.latitude))["zone"]
        if at and at["inside"]:
            zone = await db.get(TrlVendZone, at["id"])
    if zone is not None and zone.kind == "NONE":
        zone = None  # counted all the same; the committee offers another zone
    rank = (await db.scalar(select(func.max(TrlVendor.waiting_rank)).where(TrlVendor.zone_id == zone.id, TrlVendor.status == "WAITING")) or 0) + 1 if zone else None
    v = TrlVendor(tenant_id=ctx.tenant_id, survey_no=await _survey_no(db, ctx.tenant_id, year), survey_year=year, name=payload.name, mobile=payload.mobile, is_woman=payload.is_woman, social=payload.social,
                  has_disability=payload.has_disability, goods=payload.goods, kind=payload.kind, zone_id=zone.id if zone else None, status="WAITING", waiting_rank=rank)
    db.add(v)
    await db.flush()
    n = payload.nominee
    db.add(TrlVendorFile(tenant_id=ctx.tenant_id, vendor_id=v.id, photo_ref=payload.photo_ref, place=payload.place, timing=payload.timing, since_year=payload.since_year, nominee_name=n.name if n else None,
                         nominee_relation=n.relation if n else None, nominee_mobile=n.mobile if n else None, counted_by=ctx.username, counted_on=today()))
    await places.save_place(db, ctx, "VENDOR", v.id, v.survey_no, payload.latitude, payload.longitude, "INSPECTOR_GPS", payload.accuracy_m)
    audit(db, ctx, "SURVEY", "vendor", v.id, None, {"surveyNo": v.survey_no, "zone": zone.code if zone else None})
    await db.commit()
    where = f"number {rank} in the waiting list of {zone.name}" if zone else "not in a zone where vending is allowed, so the committee offers one"
    return {"surveyNo": v.survey_no, "message": f"{v.name} is counted as {v.survey_no}, {where}."}


@router.get("/vending/vendors/{key}/photo")
async def vendor_photo(key: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("vending.view")
    from .vending import _vendor
    f = await _file(db, await _vendor(db, ctx.tenant_id, key))
    if f is None or not f.photo_ref or not upload_exists(ctx.tenant_id, f.photo_ref):
        raise not_found("There is no photo of this vendor.")
    return FileResponse(STORAGE_DIR / ctx.tenant_id / f.photo_ref, media_type={v: k for k, v in ALLOWED_TYPES.items()}[f.photo_ref.rsplit(".", 1)[1]])


@router.put("/vending/vendors/{key}/nominee")
async def set_nominee(key: str, payload: NomineeIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The husband, wife, son or daughter who may take the certificate over if the vendor dies or can no longer work."""
    ctx.require("vending.manage")
    from .vending import _vendor, vendor_detail
    v = await _vendor(db, ctx.tenant_id, key, lock=True)
    f = await _file(db, v)
    if f is None:
        f = TrlVendorFile(tenant_id=ctx.tenant_id, vendor_id=v.id, counted_by=ctx.username, counted_on=today())
        db.add(f)
    f.nominee_name, f.nominee_relation, f.nominee_mobile = payload.name, payload.relation, payload.mobile
    audit(db, ctx, "NOMINEE", "vendor", v.id, None, {"relation": payload.relation})
    await db.commit()
    return {"vendor": await vendor_detail(db, v), "message": f"{payload.name} is {v.name}'s nominee."}


@router.post("/vending/vendors/{key}/renew")
async def renew_certificate(key: str, payload: CounterMoneyIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Renews a certificate of vending at the licensing counter, on its fee, from the day it would have ended."""
    ctx.require("counter.collect")
    from .vending import PAY_WORDS, _tell_user_charges, _vendor, vendor_detail
    v = await _vendor(db, ctx.tenant_id, key, lock=True)
    earlier = await db.scalar(select(TrlReceipt).where(TrlReceipt.tenant_id == ctx.tenant_id, TrlReceipt.idempotency_key == payload.idempotency_key))
    if earlier is not None:
        return {"vendor": await vendor_detail(db, v), "receiptNo": earlier.receipt_no, "message": f"Already paid, receipt {earlier.receipt_no}."}
    if payload.mode not in await get_setting(db, ctx.tenant_id, "counter.modes"):
        raise bad_request("The counter does not take that way of paying.")
    q = await renewal_of(db, v)
    if not q["canRenew"]:
        raise conflict(q["reason"])
    now, fee, gst = today(), Decimal(str(q["fee"])), Decimal(str(q["gst"]))
    zone = await db.get(TrlVendZone, v.zone_id) if v.zone_id else None
    no = None
    if fee + gst > 0:
        no = await new_receipt_no(db, ctx.tenant_id, licence_year_of(now))
        receipt = TrlReceipt(tenant_id=ctx.tenant_id, receipt_no=no, ward_id=zone.ward_id if zone else None, amount=fee + gst, payment_mode=payload.mode, channel="COUNTER", idempotency_key=payload.idempotency_key,
                             payer_name=v.name, payer_mobile=v.mobile, allocation_json=dumps({"VENDING_RENEWAL": float(fee), **({"GST": float(gst)} if gst else {})}),
                             verification_code=document_code("TRL_RECEIPT", no, fee + gst), collected_by=ctx.username, receipt_date=now)
        db.add(receipt)
        await db.flush()
        for component, amount, text in (("VENDING_RENEWAL", fee, "Renewing certificate of vending"), ("GST", gst, f"GST of {q['gstPercent']:g}% on renewing certificate")):
            if amount <= 0:
                continue
            common = dict(tenant_id=ctx.tenant_id, ward_id=receipt.ward_id, entry_date=now, component=component, bucket="CURRENT", account_head=await account_head(db, ctx.tenant_id, component), created_by=ctx.username)
            db.add(TrlLedger(**common, txn_type="DEMAND", amount=amount, reference_no=v.cov_no, narration=f"{text} {v.cov_no}, {v.name}"))
            db.add(TrlLedger(**common, txn_type="PAYMENT", amount=-amount, payment_mode=payload.mode, receipt_id=receipt.id, reference_no=no, narration=f"Paid {PAY_WORDS[payload.mode]}, {v.cov_no}"))
    db.add(TrlVendorRenewal(tenant_id=ctx.tenant_id, vendor_id=v.id, on_date=now, old_valid_to=v.valid_to, new_valid_to=q["validTo"], fee=fee + gst, receipt_no=no, created_by=ctx.username))
    v.valid_to = q["validTo"]
    await _tell_user_charges(db, ctx, v.id)
    audit(db, ctx, "RENEW", "vendor", v.id, None, {"covNo": v.cov_no, "validTo": v.valid_to, "receiptNo": no})
    await db.commit()
    return {"vendor": await vendor_detail(db, v), "receiptNo": no, "message": f"{v.cov_no} is renewed to {_day(v.valid_to)}" + (f", receipt {no}." if no else ".") + (" The cash goes into your day-end close." if no and payload.mode == "CASH" else "")}


@router.post("/vending/vendors/{key}/pass-on")
async def pass_on(key: str, payload: PassOnIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """The certificate passes to the nominee when the vendor has died or can no longer work. It keeps its number, spot and last day."""
    ctx.require("vending.manage")
    from .vending import _tell_user_charges, _vendor, vendor_detail
    v = await _vendor(db, ctx.tenant_id, key, lock=True)
    f = await _file(db, v)
    if v.status != "CERTIFIED":
        raise conflict("Only a certificate in force can pass to a nominee.")
    if f is None or not f.nominee_name:
        raise conflict("No nominee is recorded for this vendor.")
    old = v.name
    db.add(TrlVendorRenewal(tenant_id=ctx.tenant_id, vendor_id=v.id, on_date=today(), old_valid_to=v.valid_to, new_valid_to=v.valid_to, fee=0, to_nominee=True, old_name=old,
                            note=f"{'Death' if payload.reason == 'DEATH' else 'Lasting illness or disability'} of the vendor. {payload.note}", created_by=ctx.username))
    v.name, v.mobile = f.nominee_name, f.nominee_mobile or v.mobile
    f.nominee_name = f.nominee_relation = f.nominee_mobile = f.photo_ref = None  # the photo was of the vendor before
    await _tell_user_charges(db, ctx, v.id)
    audit(db, ctx, "PASS_ON", "vendor", v.id, {"name": old}, {"name": v.name, "reason": payload.reason})
    await db.commit()
    return {"vendor": await vendor_detail(db, v), "message": f"{v.cov_no} now belongs to {v.name}. Print a new ID card."}


# ------------------------------------------------------------------------------------------------
# The committee: members, meetings and reasons
# ------------------------------------------------------------------------------------------------

async def _members(db: AsyncSession, tenant_id: str) -> List[TrlTvcMember]:
    """Those whose term has not ended."""
    M = TrlTvcMember
    return list((await db.execute(select(M).where(M.tenant_id == tenant_id, or_(M.term_to.is_(None), M.term_to >= today())).order_by(M.name))).scalars().all())


@router.get("/vending/committee")
async def committee(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """Whether the committee is made up as the scheme asks, and how many members a meeting needs."""
    ctx.require("vending.view")
    s, rows = await get_setting(db, ctx.tenant_id, "vending.meeting"), await _members(db, ctx.tenant_id)
    vendors = [m for m in rows if m.role == "VENDOR"]
    share = round(100 * len(vendors) / len(rows)) if rows else 0
    women = round(100 * sum(1 for m in vendors if m.is_woman) / len(vendors)) if vendors else 0
    problems = ([] if any(m.role == "CHAIR" for m in rows) else ["The committee has no chair."]) + \
        ([f"Vendors hold {share}% of the seats; the scheme asks for at least {s['vendorSharePercent']}%."] if share < int(s["vendorSharePercent"]) else []) + \
        ([f"Women are {women}% of the vendors' members; the scheme asks for at least {s['vendorWomenPercent']}%."] if women < int(s["vendorWomenPercent"]) else [])
    return {"members": len(rows), "vendorShare": share, "vendorWomen": women, "quorum": _quorum(len(rows), s), "problems": problems, "canManage": ctx.can("vending.manage")}


def _quorum(members: int, s: Dict) -> int:
    return max(1, -(-members * int(s["quorumPercent"]) // 100))


@router.post("/vending/members", status_code=201)
async def add_member(payload: MemberIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("vending.manage")
    if payload.term_to and payload.term_to < today():
        raise bad_request("The term has already ended.")
    rows = await _members(db, ctx.tenant_id)
    if payload.role == "CHAIR" and any(m.role == "CHAIR" for m in rows):
        raise conflict("The committee has a chair. End that term first.")
    m = TrlTvcMember(tenant_id=ctx.tenant_id, name=payload.name, role=payload.role, is_woman=payload.is_woman, term_to=payload.term_to)
    db.add(m)
    await db.flush()
    audit(db, ctx, "MEMBER", "tvc_member", m.id, None, {"name": m.name, "role": m.role})
    await db.commit()
    return {"id": m.id, "message": f"{m.name} joins the committee."}


@router.post("/vending/members/{member_id}/end")
async def end_member(member_id: str, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Ends a member's term; the row stays, so past meetings still name them."""
    ctx.require("vending.manage")
    m = await db.scalar(select(TrlTvcMember).where(TrlTvcMember.tenant_id == ctx.tenant_id, TrlTvcMember.id == member_id).with_for_update())
    if m is None:
        raise not_found("No such member.")
    m.term_to = today() - datetime.timedelta(days=1)
    audit(db, ctx, "MEMBER_END", "tvc_member", m.id, None, {"name": m.name})
    await db.commit()
    return {"message": f"{m.name} is no longer on the committee."}


async def _meeting_row(db: AsyncSession, m: TrlTvcMeeting) -> Dict[str, Any]:
    done = (await db.execute(select(TrlTvcDecision.ref_no, TrlTvcDecision.text, TrlTvcReason.reason).join(TrlTvcReason, TrlTvcReason.decision_id == TrlTvcDecision.id)
                             .where(TrlTvcReason.tenant_id == m.tenant_id, TrlTvcReason.meeting_no == m.meeting_no).order_by(TrlTvcDecision.ref_no))).all()
    return {"meetingNo": m.meeting_no, "on": m.on_date, "place": m.place, "agenda": loads(m.agenda_json, []), "status": m.status, "present": loads(m.present_json, []), "membersThen": m.members_then, "minutes": m.minutes,
            "decisions": [{"refNo": r, "text": t, "reason": w} for r, t, w in done]}


@router.get("/vending/meetings")
async def list_meetings(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    """The committee's meetings, those still to be held first."""
    ctx.require("vending.view")
    T = TrlTvcMeeting
    stmt = select(T).where(T.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(T.meeting_no.ilike(like), T.place.ilike(like), T.agenda_json.ilike(like), T.minutes.ilike(like)))
    rows, total = await paginate(db, stmt.order_by((T.status != "PLANNED"), case((T.status == "PLANNED", T.on_date)), T.on_date.desc(), T.meeting_no.desc()), skip, limit)
    return page([await _meeting_row(db, m) for (m,) in rows], total, skip, limit)


@router.post("/vending/meetings", status_code=201)
async def plan_meeting(payload: MeetingIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("vending.manage")
    from .vending import _new_ref
    agenda = [a.strip() for a in payload.agenda if a.strip()]
    if not agenda:
        raise bad_request("Say what the meeting is about.")
    if payload.on_date < today():
        raise bad_request("A meeting is planned for today or later.")
    m = TrlTvcMeeting(tenant_id=ctx.tenant_id, meeting_no=await _new_ref(db, ctx.tenant_id, "meeting", 3), on_date=payload.on_date, place=payload.place, agenda_json=dumps([a[:300] for a in agenda]), created_by=ctx.username)
    db.add(m)
    audit(db, ctx, "MEETING", "tvc_meeting", m.meeting_no, None, {"on": m.on_date})
    await db.commit()
    return {"meeting": await _meeting_row(db, m), "message": f"Meeting {m.meeting_no} is planned for {_day(m.on_date)}."}


@router.post("/vending/meetings/{meeting_no}/held")
async def meeting_held(meeting_no: str, payload: MeetingHeldIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Who came, the minutes, and each decision with its reason. Decisions need enough members present."""
    ctx.require("vending.manage")
    from .vending import _decide, _zone
    m = await db.scalar(select(TrlTvcMeeting).where(TrlTvcMeeting.tenant_id == ctx.tenant_id, func.upper(TrlTvcMeeting.meeting_no) == meeting_no.strip().upper()).with_for_update())
    if m is None:
        raise not_found(f"No meeting {meeting_no}.")
    if m.status != "PLANNED":
        raise conflict("This meeting is already recorded.")
    if m.on_date > today():
        raise conflict(f"The meeting is on {_day(m.on_date)}.")
    rows = await _members(db, ctx.tenant_id)
    came = [r for r in rows if r.id in set(payload.present)]
    if len(came) != len(set(payload.present)):
        raise bad_request("One of those present is not on the committee.")
    needed = _quorum(len(rows), await get_setting(db, ctx.tenant_id, "vending.meeting"))
    if payload.decisions and len(came) < needed:
        raise conflict(f"{len(came)} of {len(rows)} members came. At least {needed} must be there to decide, so record the meeting without decisions.")
    m.status, m.present_json, m.members_then, m.minutes = "HELD", dumps([r.name for r in came]), len(rows), payload.minutes
    refs = []
    for d in payload.decisions:
        zone = await _zone(db, ctx.tenant_id, d.zone) if d.zone else None
        row = await _decide(db, ctx, kind="OTHER", text=d.text, on=m.on_date, zone_id=zone.id if zone else None)
        db.add(TrlTvcReason(tenant_id=ctx.tenant_id, decision_id=row.id, meeting_no=m.meeting_no, reason=d.reason))
        refs.append(row.ref_no)
    audit(db, ctx, "MEETING_HELD", "tvc_meeting", m.meeting_no, None, {"present": len(came), "decisions": refs})
    await db.commit()
    return {"meeting": await _meeting_row(db, m), "message": f"Meeting {m.meeting_no} is recorded: {len(came)} of {len(rows)} members came" + (f", {len(refs)} decision{'' if len(refs) == 1 else 's'}." if refs else ".")}


async def reasons_of(db: AsyncSession, decision_ids: List[str]) -> Dict[str, Dict[str, str]]:
    rows = (await db.execute(select(TrlTvcReason).where(TrlTvcReason.decision_id.in_(decision_ids or [""])))).scalars().all()
    return {r.decision_id: {"reason": r.reason, "meetingNo": r.meeting_no} for r in rows}


async def next_and_last(db: AsyncSession, tenant_id: str, stored: Dict) -> Dict[str, Any]:
    """The next meeting and the last audit from the records here; before any is kept, the dates the city typed in."""
    meeting = await db.scalar(select(func.min(TrlTvcMeeting.on_date)).where(TrlTvcMeeting.tenant_id == tenant_id, TrlTvcMeeting.status == "PLANNED"))
    any_meeting = meeting or await db.scalar(select(TrlTvcMeeting.id).where(TrlTvcMeeting.tenant_id == tenant_id).limit(1))
    last = await db.scalar(select(func.max(TrlSocialAudit.on_date)).where(TrlSocialAudit.tenant_id == tenant_id))
    return {**stored, "nextMeeting": meeting.isoformat() if meeting else None if any_meeting else stored.get("nextMeeting"), "lastAudit": last.isoformat() if last else stored.get("lastAudit")}


# ------------------------------------------------------------------------------------------------
# The charter and social audits
# ------------------------------------------------------------------------------------------------

def _charter_row(c: Optional[TrlVendCharter]) -> Optional[Dict[str, Any]]:
    return {"version": c.version, "publishedOn": c.published_on, "items": loads(c.items_json, [])} if c else None


async def _charter(db: AsyncSession, tenant_id: str) -> Optional[TrlVendCharter]:
    return await db.scalar(select(TrlVendCharter).where(TrlVendCharter.tenant_id == tenant_id).order_by(TrlVendCharter.version.desc()).limit(1))


@router.get("/vending/charter")
async def get_charter(ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("vending.view")
    return {"charter": _charter_row(await _charter(db, ctx.tenant_id)), "canManage": ctx.can("vending.manage")}


@router.post("/vending/charter", status_code=201)
async def publish_charter(payload: CharterIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """Publishes the charter: what a vendor can expect, and within how many days. Anyone can read the newest version."""
    ctx.require("vending.manage")
    last = await _charter(db, ctx.tenant_id)
    c = TrlVendCharter(tenant_id=ctx.tenant_id, version=(last.version if last else 0) + 1, items_json=dumps([{"promise": i.promise, "days": i.days} for i in payload.items]), published_on=today(), published_by=ctx.username)
    db.add(c)
    audit(db, ctx, "CHARTER", "vend_charter", None, None, {"version": c.version})
    await db.commit()
    return {"charter": _charter_row(c), "message": f"Version {c.version} of the charter is published."}


@router.get("/public/vending-charter")
async def public_charter(tenant: str = Query(..., min_length=2, max_length=50), db: AsyncSession = Depends(get_read_db)):
    """The vendors' charter, for anyone, without signing in."""
    from .licensing import city_name
    t = tenant.strip().upper()
    c = await _charter(db, t)
    return {"charter": _charter_row(c), "city": await city_name(db, t) if c else None}


def _audit_row(a: TrlSocialAudit) -> Dict[str, Any]:
    found = loads(a.findings_json, [])
    return {"auditNo": a.audit_no, "on": a.on_date, "auditor": a.auditor, "vendorsHeard": a.vendors_heard, "findings": found, "open": sum(1 for f in found if not f.get("doneOn"))}


@router.get("/vending/social-audits")
async def list_audits(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100), ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("vending.view")
    S = TrlSocialAudit
    stmt = select(S).where(S.tenant_id == ctx.tenant_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(S.audit_no.ilike(like), S.auditor.ilike(like), S.findings_json.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(S.on_date.desc(), S.audit_no.desc()), skip, limit)
    return page([_audit_row(a) for (a,) in rows], total, skip, limit)


@router.post("/vending/social-audits", status_code=201)
async def record_audit(payload: SocialAuditIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("vending.manage")
    from .vending import _new_ref
    if payload.on_date > today():
        raise bad_request("An audit is recorded after it is held.")
    a = TrlSocialAudit(tenant_id=ctx.tenant_id, audit_no=await _new_ref(db, ctx.tenant_id, "audit", 3), on_date=payload.on_date, auditor=payload.auditor, vendors_heard=payload.vendors_heard,
                       findings_json=dumps([{"text": f.strip()[:500], "action": None, "doneOn": None} for f in payload.findings if f.strip()]), created_by=ctx.username)
    db.add(a)
    audit(db, ctx, "SOCIAL_AUDIT", "social_audit", a.audit_no, None, {"findings": len(payload.findings)})
    await db.commit()
    return {"audit": _audit_row(a), "message": f"Audit {a.audit_no} is recorded."}


@router.post("/vending/social-audits/{audit_no}/findings/{index}/done")
async def finding_done(audit_no: str, index: int, payload: FindingDoneIn, ctx: TrlContext = Depends(trl_context), db: AsyncSession = Depends(get_write_db)):
    """What was done about one finding."""
    ctx.require("vending.manage")
    a = await db.scalar(select(TrlSocialAudit).where(TrlSocialAudit.tenant_id == ctx.tenant_id, TrlSocialAudit.audit_no == audit_no.strip().upper()).with_for_update())
    found = loads(a.findings_json, []) if a else []
    if a is None or not 0 <= index < len(found):
        raise not_found("No such finding.")
    if found[index].get("doneOn"):
        raise conflict("This finding is already put right.")
    found[index].update(action=payload.action, doneOn=today().isoformat())
    a.findings_json = dumps(found)
    audit(db, ctx, "FINDING_DONE", "social_audit", a.audit_no, None, {"index": index})
    await db.commit()
    return {"audit": _audit_row(a), "message": "Recorded." if any(not f.get("doneOn") for f in found) else f"Every finding of {a.audit_no} is put right."}

"""
Third parties in an RTI application (Section 11, SRS GRV-FR-021). When what was asked for includes someone else's confidential
information, the PIO writes to them within 5 days of the application; they have 10 days to agree or object, and the reply is then due
within 40 days instead of 30 (Section 11(3)). The PIO still decides, but not before they have answered or their time is up; they
are told what was decided, and that they may appeal if it is given over their objection. All of these days are the `rti.time` rule.
"""
import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.grv_models import GrvRtiAppeal, GrvRtiApplication, GrvRtiThirdParty, utcnow
from app.db.session import get_write_db
from app.schemas.grv import RtiThirdPartyAnswerIn, RtiThirdPartyIn
from .common import GrvContext, bad_request, conflict, get_setting, grv_context, mask_mobile, not_found, notify, people, short_name

router = APIRouter(prefix="/rti")
T = GrvRtiThirdParty


async def _all(db: AsyncSession, a: GrvRtiApplication) -> List[GrvRtiThirdParty]:
    return list((await db.execute(select(T).where(T.application_id == a.id).order_by(T.notice_at, T.id))).scalars().all())


def _waiting(t: GrvRtiThirdParty, now: datetime.datetime) -> bool:
    return t.response is None and t.outcome is None and now <= t.respond_by


async def listed(db: AsyncSession, ctx: GrvContext, a: GrvRtiApplication) -> List[Dict]:
    from .rti import is_pio, may_route
    rows = await _all(db, a)
    names = await people(db, [x for t in rows for x in (t.notice_by, t.recorded_by)])
    may_record = a.status == "WITH_PIO" and ((ctx.can("rti.reply") and is_pio(ctx, a)) or may_route(ctx, a))
    now = utcnow()
    return [{
        "id": t.id, "name": t.name, "address": t.address, "mobileMasked": mask_mobile(t.mobile), "email": t.email, "information": t.information,
        "noticeAt": t.notice_at, "noticeLate": t.notice_late, "noticeByName": short_name(names.get(t.notice_by)) or t.notice_by,
        "respondBy": t.respond_by, "waiting": _waiting(t, now), "response": t.response, "responseText": t.response_text,
        "respondedAt": t.responded_at, "outcome": t.outcome, "canRecord": may_record and t.response is None,
    } for t in rows]


async def _tell(db: AsyncSession, a: GrvRtiApplication, t: GrvRtiThirdParty, template: str, text: str) -> None:
    """By SMS or e-mail when they gave one, else a letter to their address (stand-in sender)."""
    channel, to = ("SMS", t.mobile) if t.mobile else ("EMAIL", t.email) if t.email else ("LETTER", t.address[:150])
    await notify(db, a.tenant_id, recipient=to, template=template, ticket_no=a.rti_no, channel=channel, message_en=f"RTI {a.rti_no}: {text}")


@router.post("/applications/{rti_no}/third-parties", status_code=201)
async def send_notice(rti_no: str, payload: RtiThirdPartyIn, ctx: GrvContext = Depends(grv_context), db: AsyncSession = Depends(get_write_db)):
    from .rti import add_event, get_application, is_pio, ist_date, load_application, tell_applicant
    a = await load_application(db, ctx, rti_no, for_update=True)
    if not (ctx.can("rti.reply") and is_pio(ctx, a)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only this application's PIO can write to a third party.")
    if a.status != "WITH_PIO" or a.received_at is None:
        raise conflict("Only while the application waits for a reply can a third party be written to.")
    name = " ".join(payload.name.split())
    if any(t.name.lower() == name.lower() and t.outcome is None for t in await _all(db, a)):
        raise conflict(f"{name} has already been written to.")
    time = await get_setting(db, ctx.tenant_id, "rti.time")
    now, day = utcnow(), datetime.timedelta(days=1)
    t = T(tenant_id=ctx.tenant_id, application_id=a.id, name=name, address=payload.address.strip(), mobile=payload.mobile,
          email=(payload.email or "").strip() or None, information=payload.information.strip(), notice_at=now, notice_by=ctx.username,
          notice_late=now > a.received_at + day * int(time["thirdPartyNoticeDays"]), respond_by=now + day * int(time["thirdPartyAnswerDays"]))
    db.add(t)
    # 40 days instead of 30. Not for life or liberty (48 hours stands), once the time is already up, or when complying with an appeal
    ordered = await db.scalar(select(GrvRtiAppeal.id).where(GrvRtiAppeal.application_id == a.id, GrvRtiAppeal.status == "DECIDED").limit(1))
    moved = False
    if not a.life_liberty and not ordered and now <= a.due_at:
        paused = (a.copy_fee_paid_at - a.copy_fee_asked_at) if a.copy_fee_paid_at and a.copy_fee_asked_at else datetime.timedelta(0)
        days = int(time["thirdPartyReplyDays"]) + (int(time["apioExtraDays"]) if a.received_by_apio else 0)
        due = a.received_at + day * days + paused
        if due > a.due_at:
            a.due_at, moved = due, True
    add_event(db, ctx, a, "THIRD_PARTY_NOTICE", f"Notice to {t.name} under Section 11; to answer by {ist_date(t.respond_by)}"
              + (f" (sent after the {time['thirdPartyNoticeDays']}-day limit)" if t.notice_late else ""), internal=True, data={"noticeLate": t.notice_late})
    await _tell(db, a, t, "RTI_THIRD_PARTY", f"someone has asked the corporation for information that concerns you: {t.information} "
                f"Say by {ist_date(t.respond_by)} whether you agree or object to it being given, and why.")
    if moved:
        add_event(db, ctx, a, "THIRD_PARTY_TIME", f"The information concerns someone else, who is being asked first (Section 11). Reply now due by {ist_date(a.due_at)}.")
        await tell_applicant(db, a, "RTI_THIRD_PARTY_TIME", f"part of the information concerns someone else, who has to be asked first. The reply is due by {ist_date(a.due_at)}.",
                             f"సమాచారం మరొకరికి సంబంధించినది; వారిని అడగాలి. సమాధానం {ist_date(a.due_at)} లోగా.")
    await db.commit()
    return await get_application(a.rti_no, ctx=ctx, db=db)


@router.post("/applications/{rti_no}/third-parties/{party_id}/answer")
async def record_answer(rti_no: str, party_id: str, payload: RtiThirdPartyAnswerIn, ctx: GrvContext = Depends(grv_context),
                        db: AsyncSession = Depends(get_write_db)):
    """What the third party said, in writing or in person. A late answer may still be recorded until the reply goes out."""
    from .rti import add_event, day_received, get_application, is_pio, load_application, may_route, tell_staff
    a = await load_application(db, ctx, rti_no, for_update=True)
    if not ((ctx.can("rti.reply") and is_pio(ctx, a)) or may_route(ctx, a)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only this application's PIO or the RTI cell can record the answer.")
    t = await db.scalar(select(T).where(T.id == party_id, T.application_id == a.id).with_for_update())
    if t is None:
        raise not_found("That third party was not found on this application.")
    if a.status != "WITH_PIO" or t.outcome is not None:
        raise conflict("The application is no longer waiting for a reply.")
    if t.response is not None:
        raise conflict("Their answer is already recorded.")
    text = (payload.text or "").strip()
    if payload.response == "OBJECTS" and len(text) < 10:
        raise bad_request("Write why they object (10 letters or more).")
    at = day_received(payload.received_on)
    if at.date() < t.notice_at.date():
        raise bad_request("They cannot have answered before the notice was sent.")
    t.response, t.response_text, t.responded_at, t.recorded_by = payload.response, text or None, max(at, t.notice_at), ctx.username
    add_event(db, ctx, a, "THIRD_PARTY_ANSWER", f"{t.name} {'agrees' if t.response == 'AGREES' else 'objects'}" + (f": {text}" if text else ""), internal=True)
    if a.pio_username != ctx.username:
        await tell_staff(db, a, a.pio_username, "RTI_THIRD_PARTY_ANSWER", f"{t.name} {'agrees' if t.response == 'AGREES' else 'objects'} to the information being given")
    await db.commit()
    return await get_application(a.rti_no, ctx=ctx, db=db)


async def settle(db: AsyncSession, ctx: GrvContext, a: GrvRtiApplication, decision: str, given: Optional[List[str]]) -> None:
    """Called by the reply: refuses it while someone still has time to answer, then tells each third party what was decided.
    When an appeal sends the application back, someone whose information was first withheld is told if it is now given."""
    from .rti import add_event, ist_date
    now = utcnow()
    parties = [t for t in await _all(db, a) if t.outcome != "GIVEN"]
    if not parties:
        return
    ids = {t.id for t in parties}
    chosen = ids if decision == "GRANTED" else set() if decision == "REFUSED" else set(given or [])
    if not chosen <= ids:
        raise bad_request("One of the third parties is not on this application.")
    for t in parties:
        if t.id in chosen and _waiting(t, now):
            raise conflict(f"{t.name} has until {ist_date(t.respond_by)} to answer. Their information cannot be given before then.")
    time = await get_setting(db, a.tenant_id, "rti.time")
    for t in parties:
        outcome = "GIVEN" if t.id in chosen else "WITHHELD"
        if t.outcome == outcome:
            continue
        t.outcome, t.outcome_at = outcome, now
        over = t.outcome == "GIVEN" and t.response == "OBJECTS"
        add_event(db, ctx, a, "THIRD_PARTY_DECIDED", f"{t.name}: information {'given' + (' over their objection' if over else '') if t.outcome == 'GIVEN' else 'not given'}", internal=True)
        await _tell(db, a, t, "RTI_THIRD_PARTY_DECIDED", ("the information about you is being given" + (" despite your objection. You may appeal to the first appellate authority "
                    f"within {time['firstAppealWithinDays']} days (Section 19(2))." if over else ".")) if t.outcome == "GIVEN" else "the information about you is not being given.")


async def remind_pios(db: AsyncSession, tenant_id: str, now: datetime.datetime) -> int:
    """A third party's time to answer is up and they said nothing: the PIO may decide without them."""
    A = GrvRtiApplication
    n = 0
    for t, a in (await db.execute(select(T, A).join(A, A.id == T.application_id).where(
            T.tenant_id == tenant_id, T.response.is_(None), T.outcome.is_(None), T.respond_by < now, A.status == "WITH_PIO"))).all():
        if await notify(db, tenant_id, recipient=a.pio_username, template="RTI_THIRD_PARTY_SILENT", ticket_no=a.rti_no, channel="IN_APP",
                        message_en=f"RTI {a.rti_no}: {t.name} did not answer in time; you can decide without them", dedupe_key=f"rti-3p-{t.id}"):
            n += 1
    return n

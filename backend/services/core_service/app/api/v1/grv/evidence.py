"""
Proof of the work done (SRS GRV-FR-016): a photo before and one after, each with where and when it was taken, and no closing
from outside the set distance of the complaint's place. Kinds of complaint settled at a desk (a wrong bill, a missing payment)
are listed in the rules; those need only a photo or scan of the result.
"""
import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.db.grv_models import GrvEvidence, GrvTicket, utcnow
from app.schemas.grv import TicketActionIn
from .common import GrvContext, bad_request, get_setting, people, short_name

CLOCK_SLACK = datetime.timedelta(minutes=10)  # phones' clocks are a little off


async def on_site(db: AsyncSession, t: GrvTicket) -> bool:
    """Is this fixed on the spot, so the photos and the distance count?"""
    return t.category_code not in await get_setting(db, t.tenant_id, "evidence.officeKinds")


async def photos(db: AsyncSession, t: GrvTicket) -> List[GrvEvidence]:
    return list((await db.execute(select(GrvEvidence).where(GrvEvidence.tenant_id == t.tenant_id, GrvEvidence.ticket_id == t.id)
                                  .order_by(GrvEvidence.added_at))).scalars().all())


def before_photo(rows: List[GrvEvidence], t: GrvTicket) -> Optional[GrvEvidence]:
    """The photo from before the present round of work."""
    return next((e for e in reversed(rows) if e.stage == "BEFORE" and e.work_round == t.reopen_count), None)


async def add_photo(db: AsyncSession, ctx: GrvContext, t: GrvTicket, stage: str, payload: TicketActionIn) -> GrvEvidence:
    """Keeps one photo as proof, after checking it was taken at the place and since the complaint came in."""
    now = utcnow()
    rows = await photos(db, t)
    before = before_photo(rows, t)
    if await on_site(db, t):
        if not payload.photo_ref:
            raise bad_request("Attach a photo of the problem before the work starts." if stage == "BEFORE" else
                              "Attach a photo of the work done: it is the proof the citizen and the quality check see.")
        if stage == "AFTER" and before is None:
            raise bad_request("Add a photo from before the work first, with Start the work.")
        if payload.latitude is None or payload.longitude is None:
            raise bad_request("Share this device's location, so the photo shows where it was taken.")
    distance = None
    if payload.latitude is not None and payload.longitude is not None:
        place = (t.longitude, t.latitude) if t.latitude is not None and t.longitude is not None else None
        if place is None and stage == "AFTER" and before is not None and before.latitude is not None:
            place = (before.longitude, before.latitude)
        if place is not None:
            distance = round(geo.distance_m((payload.longitude, payload.latitude), place), 1)
            radius = float((await get_setting(db, t.tenant_id, "evidence")).get("radiusM", 100))
            if distance > radius and await on_site(db, t):
                away = f"{distance:.0f} m" if distance < 1000 else f"{distance / 1000:.1f} km"
                raise bad_request(f"You are {away} from the complaint's place; the photo must be taken within {radius:.0f} m of it. "
                                  "If the place on the complaint is wrong, ask the department's officer to correct it.")
    taken = payload.photo_taken_at
    if taken is not None:
        taken = taken.astimezone(datetime.timezone.utc).replace(tzinfo=None) if taken.tzinfo else taken
        since = before.added_at if stage == "AFTER" and before is not None else t.created_at
        if taken < since - CLOCK_SLACK:
            raise bad_request("This photo is older than the " + ("work" if since is not t.created_at else "complaint") + ". Take a new one now.")
        if taken > now + CLOCK_SLACK:
            raise bad_request("The photo's time is in the future. Check the date and time on this device.")
    row = GrvEvidence(tenant_id=t.tenant_id, ticket_id=t.id, work_round=t.reopen_count, stage=stage, photo_ref=payload.photo_ref,
                      latitude=payload.latitude, longitude=payload.longitude, distance_m=distance, taken_at=taken,
                      added_by=ctx.username, added_at=now)
    db.add(row)
    return row


async def evidence_view(db: AsyncSession, rows: List[GrvEvidence], public: bool) -> List[Dict[str, Any]]:
    """Newest round first. The citizen sees the photos and when they were taken; staff also see where, how far off and by whom."""
    names = {} if public else await people(db, [e.added_by for e in rows])
    out = []
    for e in sorted(rows, key=lambda x: (-x.work_round, x.stage == "AFTER", x.added_at)):
        item: Dict[str, Any] = {"stage": e.stage, "round": e.work_round, "photoRef": e.photo_ref, "takenAt": e.taken_at or e.added_at}
        if not public:
            item.update({"latitude": e.latitude, "longitude": e.longitude, "distanceM": e.distance_m, "addedAt": e.added_at,
                         "addedByName": short_name(names.get(e.added_by)) or e.added_by})
        out.append(item)
    return out

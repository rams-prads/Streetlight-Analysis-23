"""
Proof of a visit (GIS phase G5, docs/TRL_GIS_PLAN.md): whether the inspector's phone was at the shop when the report was sent,
and what the city learns about where the shop stands.

- The shop's position comes from the one rule in places.py. Within `inspection.atPlaceMetres` of it the visit is ON_SITE;
  further, it is AWAY, the inspector says why and the supervisor sees it.
- A position that is only approximate cannot prove anything either way: a phone inside the shop's ward gives the FIRST_FIX.
- A report with no position is kept, and shows to the supervisor as NO_POSITION.
- A precise phone position (`inspection.goodAccuracyM`) taken on site becomes the shop's position. When a later visit
  disagrees by more than the radius, the inspector is asked whether to move the shop; nothing moves without a yes.
"""
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo
from app.core.module_kit import bad_request, today, utcnow
from app.db.trl_models import TrlEstablishment, TrlInspection, TrlSuspect, TrlVisitProof

from . import places
from .common import TrlContext, get_setting

STATUS_TEXT = {"ON_SITE": "At the place", "AWAY": "Away from the place", "FIRST_FIX": "Position taken for the first time",
               "NO_POSITION": "No position recorded"}


@dataclass
class Shop:
    """The record a visit goes to, and where it stands now."""
    kind: str  # ESTABLISHMENT or SUSPECT
    ref: places.Ref
    number: str
    name: str
    road: Optional[str]
    spot: Optional[places.Spot]


@dataclass
class Check:
    """What a phone position means for a visit."""
    status: str
    radius_m: int
    good_accuracy_m: int
    shop: Shop
    distance_m: Optional[int] = None
    accuracy_ok: bool = False
    needs_reason: bool = False
    can_move: bool = False
    will_learn: bool = False

    def as_dict(self) -> Dict[str, Any]:
        s = self.shop.spot
        return {"status": self.status, "statusText": STATUS_TEXT[self.status], "distanceM": self.distance_m, "radiusM": self.radius_m,
                "goodAccuracyM": self.good_accuracy_m, "accuracyOk": self.accuracy_ok, "needsReason": self.needs_reason,
                "canMove": self.can_move, "willLearn": self.will_learn,
                "shopApproximate": s is None or s.approximate, "shopSourceText": places.SOURCE_TEXT.get(s.source, s.source) if s else ""}


async def directions_url(db: AsyncSession, tenant_id: str, lat: float, lng: float) -> str:
    """A link that opens directions in the phone's map app; the city chooses which (setting `map.directionsUrl`)."""
    template = (await get_setting(db, tenant_id, "map")).get("directionsUrl") or "geo:{lat},{lng}"
    return template.replace("{lat}", f"{lat:.6f}").replace("{lng}", f"{lng:.6f}")


async def shops_of(db: AsyncSession, tenant_id: str, visits) -> Dict[str, Shop]:
    """The shop of each visit, by visit id, with its position."""
    est_ids = [v.establishment_id for v in visits if v.establishment_id]
    sus_ids = [v.suspect_id for v in visits if not v.establishment_id and v.suspect_id]
    ests = {e.id: e for e in (await db.execute(select(TrlEstablishment).where(
        TrlEstablishment.tenant_id == tenant_id, TrlEstablishment.id.in_(est_ids or [""])))).scalars().all()}
    suspects = {s.id: s for s in (await db.execute(select(TrlSuspect).where(
        TrlSuspect.tenant_id == tenant_id, TrlSuspect.id.in_(sus_ids or [""])))).scalars().all()}
    spots = await places.resolve(db, tenant_id, "ESTABLISHMENT", [places.est_ref(e) for e in ests.values()])
    spots.update(await places.resolve(db, tenant_id, "SUSPECT", [places.suspect_ref(s) for s in suspects.values()]))
    out: Dict[str, Shop] = {}
    for v in visits:
        e = ests.get(v.establishment_id) if v.establishment_id else None
        s = suspects.get(v.suspect_id) if not v.establishment_id else None
        if e is not None:
            out[v.id] = Shop("ESTABLISHMENT", places.est_ref(e), e.licence_no, e.name, e.road_name, spots.get(e.id))
        elif s is not None:
            name = s.sign_text or " ".join(x for x in (s.door_no, s.road_name) if x) or s.ref_no
            out[v.id] = Shop("SUSPECT", places.suspect_ref(s), s.ref_no, name, s.road_name, spots.get(s.id))
    return out


async def assess(db: AsyncSession, ctx: TrlContext, visit: TrlInspection, lat: Optional[float], lng: Optional[float],
                 accuracy_m: Optional[int]) -> Check:
    tid = ctx.tenant_id
    settings = await get_setting(db, tid, "inspection")
    shop = (await shops_of(db, tid, [visit]))[visit.id]
    radius, good = int(settings.get("atPlaceMetres") or 75), int(settings.get("goodAccuracyM") or 25)
    check = Check("NO_POSITION", radius, good, shop)
    if lat is None or lng is None:
        return check
    check.accuracy_ok = accuracy_m is not None and accuracy_m <= good
    spot = shop.spot
    if spot is not None and not spot.approximate:
        check.distance_m = int(round(geo.distance_m((lng, lat), (spot.lng, spot.lat))))
        if check.distance_m <= radius:
            check.status = "ON_SITE"
            check.will_learn = check.accuracy_ok and spot.source != "INSPECTOR_GPS"
            return check
    else:
        ward = (await places.ward_shapes(db, tid)).get(shop.ref[3])
        if ward is None or geo.contains(ward, lng, lat):
            check.status, check.will_learn = "FIRST_FIX", check.accuracy_ok
            return check
    check.status, check.needs_reason, check.can_move = "AWAY", True, ctx.can("map.edit")
    return check


async def prove(db: AsyncSession, ctx: TrlContext, visit: TrlInspection, lat: Optional[float], lng: Optional[float],
                accuracy_m: Optional[int], reason: Optional[str], move_shop: bool) -> Tuple[Check, bool]:
    """
    Keeps the proof with the report, and moves the shop when the visit earns it. Refuses an AWAY report with no reason.
    Returns what the position meant, and whether the shop's position was set from this visit.
    """
    check = await assess(db, ctx, visit, lat, lng, accuracy_m)
    reason = (reason or "").strip() or None
    if check.needs_reason and (not reason or len(reason) < 5):
        how_far = f"{check.distance_m:,} m from the shop" if check.distance_m is not None else "outside the shop's ward"
        raise bad_request(f"You are {how_far}. Say why before sending the report.")
    move = bool(move_shop) and check.status == "AWAY"
    if move and not check.can_move:
        raise bad_request("Your role does not move a shop on the map.")
    if move and not check.accuracy_ok:
        raise bad_request(f"Your phone's position is not precise enough to move the shop. It must be within {check.good_accuracy_m} m.")
    placed = move or check.will_learn
    spot = check.shop.spot
    if placed:
        await places.save_place(db, ctx, check.shop.kind, check.shop.ref[0], check.shop.number, lat, lng, "INSPECTOR_GPS", accuracy_m)
    db.add(TrlVisitProof(tenant_id=ctx.tenant_id, inspection_id=visit.id, status=check.status, latitude=lat, longitude=lng,
                         accuracy_m=accuracy_m, shop_latitude=spot.lat if spot else None, shop_longitude=spot.lng if spot else None,
                         shop_source=spot.source if spot else None, distance_m=check.distance_m,
                         away_reason=reason if check.status == "AWAY" else None, placed=placed, recorded_by=ctx.username,
                         recorded_on=today(), recorded_at=utcnow()))
    visit.latitude, visit.longitude, visit.distance_m = lat, lng, check.distance_m
    return check, placed


def proof_dict(p: Optional[TrlVisitProof]) -> Optional[Dict[str, Any]]:
    if p is None:
        return None
    return {"status": p.status, "statusText": STATUS_TEXT.get(p.status, p.status), "distanceM": p.distance_m, "accuracyM": p.accuracy_m,
            "reason": p.away_reason, "placed": p.placed, "lat": p.latitude, "lng": p.longitude,
            "shopLat": p.shop_latitude, "shopLng": p.shop_longitude,
            "shopApproximate": p.shop_source in places.APPROXIMATE if p.shop_source else True}


async def proof_of(db: AsyncSession, visit_id: str) -> Optional[TrlVisitProof]:
    return await db.scalar(select(TrlVisitProof).where(TrlVisitProof.inspection_id == visit_id))

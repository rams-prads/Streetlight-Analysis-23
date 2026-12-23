"""Fines given on the spot (SRS UCH-FR-009) and waste fetched once for a charge: debris, an event, garden waste (UCH-FR-010)."""
import datetime
from decimal import Decimal
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, not_found, page, paginate, today, utcnow
from app.core.uch_calc import ZERO, add_months, money, number_text, rupee, vehicle_number, inr
from app.db.session import get_read_db, get_write_db
from app.db.uch_models import UchFine, UchPickup, UchUser
from app.schemas.uch import FineIn, FineMoveIn, PickupDoneIn, PickupIn, ReasonIn
from .common import (
    UchContext, audit, balances, charge_once, day_text, get_setting, history, named, new_doc_no, note, owed, owed_by, post, tax_for, tell, uch_context, user_ref, ward_here, ward_number, ward_or_refuse, wards_of,
)
from .money import load
from .uploads import need_photo
from .users import find_user

router = APIRouter()
FINE_TEXT = {"DUE": "To be paid", "PAID": "Paid", "ADDED": "Added to the property's dues", "REMOVED": "Removed"}
PICKUP_TEXT = {"ASKED": "To be paid", "READY": "To be fetched", "DONE": "Fetched", "CANCELLED": "Cancelled"}


# ------------------------------------------------------------------------------------------------
# Fines
# ------------------------------------------------------------------------------------------------

def fine_dict(f: UchFine, wards: Dict, kinds: Optional[list] = None, user_no: Optional[str] = None) -> Dict:
    k = named(kinds or [], f.offence_code)
    return {"fineNo": f.fine_no, "offenceCode": f.offence_code, "offence": f.offence, "offenceTe": k["nameTe"] if k else None, "amount": f.amount, "times": f.times, "name": f.name, "mobile": f.mobile, "vehicleNo": f.vehicle_no, "userNo": user_no,
            "wardNumber": ward_number(wards, f.ward_id), "place": f.place, "latitude": f.latitude, "longitude": f.longitude, "photoRef": f.photo_ref, "note": f.note, "state": f.state, "stateText": FINE_TEXT[f.state], "payBy": f.pay_by,
            "late": f.state == "DUE" and f.pay_by < today(), "issuedBy": f.issued_by, "issuedOn": f.issued_on, "issuedAt": f.issued_at}


async def _times_before(db: AsyncSession, tenant_id: str, months: int, mobile: Optional[str], vehicle: Optional[str], user_id: Optional[str], offence: str) -> int:
    who = [c for c in (UchFine.mobile == mobile if mobile else None, UchFine.vehicle_no == vehicle if vehicle else None, UchFine.user_id == user_id if user_id else None) if c is not None]
    if not who:
        return 0
    return await db.scalar(select(func.count()).select_from(UchFine).where(UchFine.tenant_id == tenant_id, UchFine.offence_code == offence, UchFine.state != "REMOVED", UchFine.issued_on >= add_months(today().replace(day=1), -months), or_(*who))) or 0


@router.get("/fines/amount")
async def fine_amount(offence: str = Query(...), mobile: Optional[str] = Query(None), vehicle: Optional[str] = Query(None), user_no: Optional[str] = Query(None, alias="userNo"), ctx: UchContext = Depends(uch_context),
                      db: AsyncSession = Depends(get_read_db)):
    """What the fine is for this person, vehicle or property, before it is given."""
    ctx.require("fines.issue")
    rules = await get_setting(db, ctx.tenant_id, "fines")
    k = named(rules["kinds"], offence)
    if k is None:
        raise bad_request("Choose what was done from the list.")
    u = await find_user(db, ctx, user_no) if user_no else None
    before = await _times_before(db, ctx.tenant_id, int(rules["repeatMonths"]), mobile, vehicle_number(vehicle or "") or None, u.id if u else None, k["code"])
    return {"amount": money(k["amounts"][min(before, len(k["amounts"]) - 1)]), "times": before + 1}


@router.post("/fines", status_code=201)
async def give_fine(p: FineIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("fines.issue")
    rules = await get_setting(db, ctx.tenant_id, "fines")
    k = named(rules["kinds"], p.offence_code)
    if k is None:
        raise bad_request("Choose what was done from the list.")
    need_photo(ctx.tenant_id, p.photo_ref, "Take a photo of what was done.")
    vehicle = vehicle_number(p.vehicle_no or "") or None
    if p.vehicle_no and not vehicle:
        raise bad_request("Enter the vehicle number as on its plate, for example TS03AB1234.")
    u = await find_user(db, ctx, p.user_no) if p.user_no else None
    ward_id = await ward_here(db, ctx.tenant_id, p.latitude, p.longitude) or (u.ward_id if u else None)
    ctx.ensure_scope(ward_id)
    before = await _times_before(db, ctx.tenant_id, int(rules["repeatMonths"]), p.mobile, vehicle, u.id if u else None, k["code"])
    amount = money(k["amounts"][min(before, len(k["amounts"]) - 1)])
    f = UchFine(tenant_id=ctx.tenant_id, fine_no=await new_doc_no(db, ctx.tenant_id, "UFN", "fine"), offence_code=k["code"], offence=k["name"], amount=amount, times=before + 1, name=p.name, mobile=p.mobile, vehicle_no=vehicle,
                user_id=u.id if u else None, ward_id=ward_id, place=p.place, latitude=p.latitude, longitude=p.longitude, photo_ref=p.photo_ref, note=p.note, pay_by=today() + datetime.timedelta(days=int(rules["payDays"])),
                issued_by=ctx.username, issued_on=today())
    db.add(f)
    await db.flush()
    ref, _ = await load(db, ctx.tenant_id, "FINE", f.fine_no)
    ref.user_id = None  # it is on its own until it is added to an account
    await charge_once(db, ctx, ref, "SPOT_FINE", amount, text=f"Fine: {k['name']}", txn="PENALTY")
    note(db, ctx, "FINE", f.fine_no, f"Fine of {inr(amount)} given at {p.place}" + (f"; the {_nth(before + 1)} time in {rules['repeatMonths']} months" if before else ""))
    await tell(db, ctx.tenant_id, p.mobile, "FINE", f"Fine {f.fine_no}: Rs {amount} for {k['name'].lower()} at {p.place}. Pay by {day_text(f.pay_by)}.", f"జరిమానా {f.fine_no}: {k['nameTe']}, రూ. {amount}. {day_text(f.pay_by)} లోగా చెల్లించండి.",
               ref=("FINE", f.fine_no), once=f"fine:{f.fine_no}")
    audit(db, ctx, "FINE_GIVEN", "fine", f.fine_no, None, {"offence": k["code"], "amount": amount, "times": f.times})
    await db.commit()
    return {"fineNo": f.fine_no, "amount": amount, "times": f.times, "message": f"Fine {f.fine_no} of {inr(amount)} given."}


def _nth(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


@router.get("/fines")
async def list_fines(state: Optional[str] = Query(None), search: Optional[str] = Query(None), offence: Optional[str] = Query(None), ward: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("fines.view")
    base = select(UchFine, UchUser.user_no).outerjoin(UchUser, UchUser.id == UchFine.user_id).where(UchFine.tenant_id == ctx.tenant_id, ctx.in_scope(UchFine.ward_id))
    if offence:
        base = base.where(UchFine.offence_code == offence.upper())
    if ward:
        base = base.where(UchFine.ward_id == ward)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchFine.fine_no, UchFine.name, UchFine.mobile, UchFine.vehicle_no, UchFine.place, UchUser.user_no)]))
    counts = {s: await db.scalar(select(func.count()).select_from(base.where(UchFine.state == s).with_only_columns(UchFine.id).subquery())) for s in FINE_TEXT}
    rows, total = await paginate(db, (base.where(UchFine.state == state.upper()) if state else base).order_by(UchFine.issued_at.desc(), UchFine.fine_no.desc()), skip, limit)
    wards, kinds = await wards_of(db, ctx.tenant_id), (await get_setting(db, ctx.tenant_id, "fines"))["kinds"]
    return {**page([fine_dict(f, wards, kinds, no) for f, no in rows], total, skip, limit), "counts": counts}


@router.get("/fines/repeat")
async def repeat_offenders(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """People and vehicles fined again and again within the city's look-back."""
    ctx.require("fines.view")
    rules = await get_setting(db, ctx.tenant_id, "fines")
    rows = (await db.execute(select(UchFine).where(UchFine.tenant_id == ctx.tenant_id, UchFine.state != "REMOVED", UchFine.issued_on >= add_months(today().replace(day=1), -int(rules["repeatMonths"])), ctx.in_scope(UchFine.ward_id))
                             .order_by(UchFine.issued_at))).scalars().all()
    people: Dict[str, Dict[str, Any]] = {}
    for f in rows:
        key = f.mobile or f.vehicle_no or f.user_id
        p = people.setdefault(key, {"name": f.name, "mobile": f.mobile, "vehicleNo": f.vehicle_no, "fines": 0, "amount": ZERO, "unpaid": 0, "offences": {}, "lastOn": f.issued_on, "lastPlace": f.place})
        p["fines"], p["amount"], p["unpaid"], p["lastOn"], p["lastPlace"], p["name"] = p["fines"] + 1, p["amount"] + f.amount, p["unpaid"] + (f.state == "DUE"), f.issued_on, f.place, f.name
        p["offences"][f.offence] = p["offences"].get(f.offence, 0) + 1
    out = [{**p, "offences": ", ".join(f"{name} ({n})" if n > 1 else name for name, n in p["offences"].items())} for p in people.values() if p["fines"] >= int(rules["repeatTimes"])]
    if search and search.strip():
        s = search.strip().lower()
        out = [p for p in out if any(s in (p[k] or "").lower() for k in ("name", "mobile", "vehicleNo"))]
    out.sort(key=lambda p: (-p["fines"], p["name"]))
    return page(out[skip:skip + limit], len(out), skip, limit)


@router.get("/fines/{no}")
async def one_fine(no: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("fines.view")
    ref, f = await load(db, ctx.tenant_id, "FINE", no)
    ctx.ensure_scope(f.ward_id)
    user_no = await db.scalar(select(UchUser.user_no).where(UchUser.id == f.user_id)) if f.user_id else None
    return {**fine_dict(f, await wards_of(db, ctx.tenant_id), (await get_setting(db, ctx.tenant_id, "fines"))["kinds"], user_no), "due": max(owed(await balances(db, ctx.tenant_id, "FINE", f.fine_no)), ZERO),
            "history": await history(db, ctx.tenant_id, "FINE", f.fine_no)}


async def add_to_dues(db: AsyncSession, ctx: UchContext, f: UchFine, u: UchUser) -> None:
    ref, _ = await load(db, ctx.tenant_id, "FINE", f.fine_no)
    ref.user_id = None
    due = owed(await balances(db, ctx.tenant_id, "FINE", f.fine_no))
    await post(db, ctx, ref, "TRANSFER", "SPOT_FINE", "FEE", -due, narration=f"Moved to account {u.user_no}")
    await post(db, ctx, user_ref(u), "TRANSFER", "SPOT_FINE", "FEE", due, narration=f"Fine {f.fine_no}: {f.offence}", reference=f.fine_no)
    f.state, f.user_id = "ADDED", u.id
    note(db, ctx, "FINE", f.fine_no, f"Added to the dues of account {u.user_no}")
    note(db, ctx, "USER", u.user_no, f"Fine {f.fine_no} of {inr(due)} added: {f.offence} at {f.place}")


@router.post("/fines/{no}/add-to-dues")
async def move_fine(no: str, p: FineMoveIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """A fine not paid on the spot goes on the property's or shop's account and is collected with its charges."""
    ctx.require("fines.issue", "recovery.manage")
    _, f = await load(db, ctx.tenant_id, "FINE", no, lock=True)
    ctx.ensure_scope(f.ward_id)
    if f.state != "DUE":
        raise bad_request(f"This fine is already {FINE_TEXT[f.state].lower()}.")
    u = await find_user(db, ctx, p.user_no, lock=True)
    await add_to_dues(db, ctx, f, u)
    audit(db, ctx, "FINE_ADDED", "fine", f.fine_no, None, {"userNo": u.user_no})
    await db.commit()
    return {"message": f"Added to the dues of {u.name}, account {u.user_no}."}


async def move_unpaid_fines(db: AsyncSession, ctx: UchContext) -> int:
    """Past the last day, a fine on somebody who has an account goes on it."""
    count = 0
    for f in (await db.execute(select(UchFine).where(UchFine.tenant_id == ctx.tenant_id, UchFine.state == "DUE", UchFine.pay_by < today(), UchFine.user_id.isnot(None)))).scalars().all():
        await add_to_dues(db, ctx, f, await db.get(UchUser, f.user_id))
        count += 1
    return count


# ------------------------------------------------------------------------------------------------
# Pickups
# ------------------------------------------------------------------------------------------------

def pickup_dict(p: UchPickup, wards: Dict, kinds: list, due: Any = None) -> Dict:
    k = named(kinds, p.kind) or {"name": p.kind, "nameTe": p.kind, "unit": ""}
    return {"pickupNo": p.pickup_no, "kind": p.kind, "kindText": k["name"], "kindTextTe": k["nameTe"], "unit": k["unit"], "unitTe": k.get("unitTe"), "forType": p.for_type, "forNo": p.for_no, "name": p.name, "mobile": p.mobile, "address": p.address,
            "wardNumber": ward_number(wards, p.ward_id), "latitude": p.latitude, "longitude": p.longitude, "quantity": p.quantity, "charge": p.charge, "gst": p.gst, "total": p.charge + p.gst, "due": due, "pickupOn": p.pickup_on,
            "late": p.state == "READY" and p.pickup_on < today(), "state": p.state, "stateText": PICKUP_TEXT[p.state], "vehicle": p.vehicle, "actualQuantity": p.actual_quantity, "photoRef": p.photo_ref, "doneBy": p.done_by, "doneAt": p.done_at,
            "note": p.note, "createdAt": p.created_at}


async def pickup_price(db: AsyncSession, ctx: UchContext, kind: str, quantity: Decimal) -> Dict[str, Any]:
    k = named((await get_setting(db, ctx.tenant_id, "pickup"))["kinds"], kind)
    if k is None:
        raise bad_request("Choose what is to be fetched from the list.")
    base, each = Decimal(str(k["base"])), Decimal(str(k["perUnit"]))
    net, gst = await tax_for(db, ctx, "PICKUP", rupee(base + each * quantity))
    words = " + ".join(x for x in (f"{inr(base)} for the trip" if base else "", f"{number_text(quantity)} {k['unit']}{'' if quantity == 1 else 's'} at {inr(each)}") if x)
    return {"charge": net, "gst": gst, "total": net + gst, "working": words, "name": k["name"]}


async def make_pickup(db: AsyncSession, ctx: UchContext, *, kind: str, name: str, mobile: Optional[str], address: str, ward_id: str, quantity: Decimal, on: datetime.date, lat: Optional[float] = None, lng: Optional[float] = None,
                      note_: Optional[str] = None, for_type: Optional[str] = None, for_no: Optional[str] = None, free: bool = False, username: Optional[str] = None) -> UchPickup:
    price = await pickup_price(db, ctx, kind, quantity)
    if free:  # paid for with the booking or permit it belongs to
        price.update({"charge": ZERO, "gst": ZERO, "total": ZERO})
    k = UchPickup(tenant_id=ctx.tenant_id, pickup_no=await new_doc_no(db, ctx.tenant_id, "UPK", "pickup"), kind=kind, for_type=for_type, for_no=for_no, name=name, mobile=mobile, username=username, address=address, ward_id=ward_id,
                  latitude=lat, longitude=lng, quantity=quantity, charge=price["charge"], gst=price["gst"], pickup_on=on, state="READY" if price["total"] == 0 else "ASKED", note=note_, created_by=ctx.username)
    db.add(k)
    await db.flush()
    ref, _ = await load(db, ctx.tenant_id, "PICKUP", k.pickup_no)
    await charge_once(db, ctx, ref, "PICKUP_CHARGE", price["charge"], gst=price["gst"], text=f"Pickup: {price['name'].lower()}")
    note(db, ctx, "PICKUP", k.pickup_no, f"Asked for {day_text(on)}" + (f", with {for_no}" if for_no else f", {inr(price['total'])}"))
    return k


@router.get("/pickups/price")
async def ask_price(kind: str = Query(...), quantity: Decimal = Query(..., gt=0, le=100000), ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("pickups.view", "portal.use")
    return await pickup_price(db, ctx, kind, quantity)


@router.post("/pickups", status_code=201)
async def ask_pickup(p: PickupIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("pickups.manage", "payment.collect", "portal.use")
    w = await ward_or_refuse(db, ctx, p.ward_id)
    lead = int((await get_setting(db, ctx.tenant_id, "pickup"))["leadDays"])
    if p.pickup_on < today() + datetime.timedelta(days=lead):
        raise bad_request(f"Choose {day_text(today() + datetime.timedelta(days=lead))} or later.")
    if p.pickup_on > today() + datetime.timedelta(days=60):
        raise bad_request("Choose a day within the next 60 days.")
    k = await make_pickup(db, ctx, kind=p.kind, name=p.name, mobile=p.mobile, address=p.address, ward_id=w.id, quantity=p.quantity, on=p.pickup_on, lat=p.latitude, lng=p.longitude, note_=p.note,
                          username=ctx.username if ctx.is_citizen else None)
    audit(db, ctx, "PICKUP_ASKED", "pickup", k.pickup_no, None, p.model_dump())
    await db.commit()
    total = k.charge + k.gst
    return {"pickupNo": k.pickup_no, "total": total, "message": f"Pickup {k.pickup_no} made." + (f" Pay {inr(total)} to confirm it." if total else "")}


@router.get("/pickups")
async def list_pickups(state: Optional[str] = Query(None), search: Optional[str] = Query(None), kind: Optional[str] = Query(None), ward: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("pickups.view")
    base = select(UchPickup).where(UchPickup.tenant_id == ctx.tenant_id, ctx.in_scope(UchPickup.ward_id))
    if kind:
        base = base.where(UchPickup.kind == kind.upper())
    if ward:
        base = base.where(UchPickup.ward_id == ward)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(*[c.ilike(like) for c in (UchPickup.pickup_no, UchPickup.name, UchPickup.mobile, UchPickup.address, UchPickup.for_no, UchPickup.vehicle)]))
    counts = {s: await db.scalar(select(func.count()).select_from(base.where(UchPickup.state == s).subquery())) for s in PICKUP_TEXT}
    order = UchPickup.pickup_on if state in ("READY", "ASKED") else UchPickup.pickup_on.desc()
    rows, total = await paginate(db, (base.where(UchPickup.state == state.upper()) if state else base).order_by(order, UchPickup.pickup_no), skip, limit)
    kinds, wards, due = (await get_setting(db, ctx.tenant_id, "pickup"))["kinds"], await wards_of(db, ctx.tenant_id), await owed_by(db, ctx.tenant_id, "PICKUP", [k.pickup_no for k, in rows])
    return {**page([pickup_dict(k, wards, kinds, due.get(k.pickup_no, ZERO)) for k, in rows], total, skip, limit), "counts": counts}


async def _pickup(db: AsyncSession, ctx: UchContext, no: str) -> UchPickup:
    k = await db.scalar(select(UchPickup).where(UchPickup.tenant_id == ctx.tenant_id, UchPickup.pickup_no == no).with_for_update())
    if k is None:
        raise not_found(f"Pickup {no} was not found.")
    return k


@router.post("/pickups/{no}/done")
async def pickup_done(no: str, p: PickupDoneIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("pickups.do")
    k = await _pickup(db, ctx, no)
    ctx.ensure_scope(k.ward_id)
    if k.state != "READY":
        raise bad_request("It has to be paid for first." if k.state == "ASKED" else f"This pickup is already {PICKUP_TEXT[k.state].lower()}.")
    need_photo(ctx.tenant_id, p.photo_ref, "Take a photo of the place after the waste is taken.")
    k.state, k.vehicle, k.actual_quantity, k.photo_ref, k.done_by, k.done_at = "DONE", p.vehicle.upper(), p.actual_quantity, p.photo_ref, ctx.username, utcnow()
    k.note = p.note or k.note
    note(db, ctx, "PICKUP", no, f"Fetched by {k.vehicle}, {p.actual_quantity:g} in all")
    await tell(db, ctx.tenant_id, k.mobile, "PICKUP_DONE", f"The waste of pickup {no} has been taken away.", f"పికప్ {no} చెత్తను తీసుకెళ్లారు.", ref=("PICKUP", no), once=f"pickup-done:{no}")
    audit(db, ctx, "PICKUP_DONE", "pickup", no, None, p.model_dump())
    await db.commit()
    return {"message": f"Pickup {no} done."}


@router.post("/pickups/{no}/cancel")
async def pickup_cancel(no: str, p: ReasonIn, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_write_db)):
    """Before the day, by the person or the office. What was paid is paid back in full."""
    ctx.require("pickups.manage", "portal.use")
    k = await _pickup(db, ctx, no)
    if not ctx.can("pickups.manage") and k.username != ctx.username:
        raise not_found(f"Pickup {no} was not found.")
    if k.state not in ("ASKED", "READY") or k.for_no:
        raise bad_request("This pickup cannot be cancelled here.")
    if ctx.is_citizen and k.pickup_on <= today():
        raise bad_request("It is too late to cancel: the vehicle is on its way.")
    from .spaces import call_off
    ref, _ = await load(db, ctx.tenant_id, "PICKUP", no)
    back = await call_off(db, ctx, ref, 100, "Pickup cancelled")
    k.state, k.note = "CANCELLED", p.reason
    note(db, ctx, "PICKUP", no, f"Cancelled: {p.reason}" + (f". {inr(back)} will be paid back" if back else ""))
    audit(db, ctx, "PICKUP_CANCELLED", "pickup", no, None, {"reason": p.reason, "refund": back})
    await db.commit()
    return {"message": "Pickup cancelled." + (f" {inr(back)} will be paid back." if back else "")}

"""
Link between Property Tax (Module 1) and Water (Module 2): the properties a citizen has under their sign-in and the water
connections on those properties.

A citizen proves a property once in Property Tax (property number plus the owner's registered mobile) and finds it listed on
every sign-in after that (PtxCitizenLink). A water connection belongs to a property when it carries that property's UPIN
(WaterConnection.upin; the old assessment number is the fallback). So a citizen who signs in finds their water connection
already listed, with no consumer number and mobile to type, and a property that has no connection yet can apply for one with the
property's details filled in.

This is the one file in Water that reads Property Tax tables, so the link is easy to see, test and switch off: setting
'integrationLinks' > 'PTX-CITIZEN' (switching it off never stops the module's own work, WB-IR-08).
"""
import re
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.water_calc import payment_status
from app.db.ptx_models import PtxCitizenLink, PtxParty, PtxProperty
from app.db.session import get_read_db, get_write_db
from app.db.water_models import WaterConnection
from .common import (
    DEFAULT_SETTINGS, WaterAPIRoute, WaterContext, audit, balances, dues_summary, get_setting, ward_maps, water_context,
)

router = APIRouter(route_class=WaterAPIRoute)

LINK_KEY = "PTX-CITIZEN"


def _digits(value: Optional[str]) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())[-10:]


async def link_enabled(db: AsyncSession, tenant_id: str) -> bool:
    """On unless the city has switched it off. A city whose settings were stored before this link existed has it on."""
    links = await get_setting(db, tenant_id, "integrationLinks")
    default = DEFAULT_SETTINGS["integrationLinks"][LINK_KEY]
    return bool((links.get(LINK_KEY) or default).get("enabled", True))


async def _my_properties(db: AsyncSession, ctx: WaterContext) -> List[Tuple[PtxCitizenLink, PtxProperty]]:
    return (await db.execute(
        select(PtxCitizenLink, PtxProperty).join(PtxProperty, PtxProperty.id == PtxCitizenLink.property_id)
        .where(PtxCitizenLink.tenant_id == ctx.tenant_id, PtxCitizenLink.username == ctx.username, PtxProperty.status == "ACTIVE")
        .order_by(PtxCitizenLink.linked_at)
    )).all()


def _on_property(prop: PtxProperty):
    """The connections that sit on a property: by its UPIN, else by the old assessment number the connection was loaded with."""
    match = [WaterConnection.upin == prop.upin]
    if prop.old_assessment_no:
        match.append(WaterConnection.old_assessment_no == prop.old_assessment_no)
    return or_(*match)


async def is_linked(db: AsyncSession, ctx: WaterContext, conn: WaterConnection) -> bool:
    """True when this connection is on a property the signed-in citizen has under their account."""
    if not ctx.username or not await link_enabled(db, ctx.tenant_id):
        return False
    for _, prop in await _my_properties(db, ctx):
        if (conn.upin and conn.upin == prop.upin) or (prop.old_assessment_no and conn.old_assessment_no == prop.old_assessment_no):
            return True
    return False


async def citizen_may_open(db: AsyncSession, ctx: WaterContext, conn: Optional[WaterConnection], mobile: Optional[str]) -> bool:
    """A citizen opens a connection by its registered mobile, or because it is on a property under their own account."""
    if conn is None:
        return False
    given = _digits(mobile)
    if given and conn.mobile_number and _digits(conn.mobile_number) == given:
        return True
    return await is_linked(db, ctx, conn)


@router.get("/citizen/my-connections")
async def my_connections(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """
    The signed-in citizen's properties (from Property Tax) and the water connection on each, with what is due. A property with no
    connection comes back with its details, so the portal can offer to apply for one with the form filled in. The mobile returned
    is the one the citizen gave when they linked the property, so it goes back only to them.
    """
    ctx.require("payment.online")
    if not await link_enabled(db, ctx.tenant_id):
        return {"enabled": False, "properties": [], "connections": []}
    wards, _ = await ward_maps(db, ctx.tenant_id)
    properties, connections, seen = [], [], set()
    for link, prop in await _my_properties(db, ctx):
        owners = (await db.execute(select(PtxParty.full_name).where(PtxParty.property_id == prop.id, PtxParty.role == "OWNER",
                                                                    PtxParty.is_current.is_(True)))).scalars().all()
        conns = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == ctx.tenant_id, WaterConnection.status != "CLOSED",
                                                                _on_property(prop)).order_by(WaterConnection.consumer_no))).scalars().all()
        w = wards.get(prop.ward_id) or {}
        properties.append({
            "upin": prop.upin, "oldAssessmentNo": prop.old_assessment_no, "doorNo": prop.door_no, "address": prop.address,
            "pincode": prop.pincode, "wardId": prop.ward_id, "wardNumber": w.get("wardNumber"), "wardName": w.get("wardName"),
            "latitude": None if prop.location_pending else prop.latitude, "longitude": None if prop.location_pending else prop.longitude,
            "ownerNames": ", ".join(owners), "relation": link.relation, "contactMobile": link.mobile_number,
            "consumerNos": [c.consumer_no for c in conns],
        })
        for c in conns:
            if c.id in seen:
                continue
            seen.add(c.id)
            bal = await balances(db, ctx.tenant_id, connection_id=c.id)
            connections.append({
                "consumerNo": c.consumer_no, "consumerName": c.consumer_name, "address": c.address, "status": c.status,
                "category": c.category_code, "isMetered": c.is_metered, "dues": dues_summary(bal), "paymentStatus": payment_status(bal),
                "upin": prop.upin, "relation": link.relation, "contactMobile": link.mobile_number,
            })
    return {"enabled": True, "properties": properties, "connections": connections}


# ------------------------------------------------------------------------------------------------
# Putting the UPIN on existing connections (a one-time job when the two registers first meet, and again as properties are added)
# ------------------------------------------------------------------------------------------------

_HOUSE_NO = re.compile(r"\bh\.?\s*no\.?\b", re.I)


def _address_key(address: Optional[str]) -> str:
    """An address reduced to what identifies it: lower case, no 'H.No', no punctuation, one space between words."""
    text = _HOUSE_NO.sub(" ", (address or "").lower())
    return " ".join(re.sub(r"[^a-z0-9\-]+", " ", text).split())


async def link_connections_to_properties(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    """
    Gives each water connection the UPIN of the property it stands on. A connection is matched to the property in its own ward with
    the same address, and only when exactly one property has it, so a doubtful match is left for staff rather than guessed. A
    connection that has no UPIN, or whose UPIN is on no property in this city, is matched; a connection whose UPIN is a real property
    is never changed. Safe to run again.
    """
    props = (await db.execute(select(PtxProperty).where(PtxProperty.tenant_id == tenant_id, PtxProperty.status == "ACTIVE"))).scalars().all()
    known = {p.upin for p in props}
    by_address: Dict[Tuple[str, str], List[PtxProperty]] = {}
    for p in props:
        by_address.setdefault((p.ward_id, _address_key(p.address)), []).append(p)
    conns = (await db.execute(select(WaterConnection).where(WaterConnection.tenant_id == tenant_id))).scalars().all()
    linked = already = unmatched = ambiguous = 0
    for c in conns:
        if c.upin and c.upin in known:
            already += 1
            continue
        found = by_address.get((c.ward_id, _address_key(c.address)), [])
        if len(found) == 1:
            c.upin = found[0].upin
            c.upin_source = "LINK"
            if not c.old_assessment_no:
                c.old_assessment_no = found[0].old_assessment_no
            linked += 1
        elif found:
            ambiguous += 1
        else:
            unmatched += 1
    await db.commit()
    return {"linked": linked, "alreadyLinked": already, "noMatchingProperty": unmatched, "needsStaffCheck": ambiguous}


@router.post("/integration/property-links/run")
async def run_property_links(ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_write_db)):
    """Staff: put the UPIN on connections that stand on a registered property (matched by ward and address)."""
    ctx.require("settings.manage")
    result = await link_connections_to_properties(db, ctx.tenant_id)
    audit(db, ctx, "PROPERTY_LINKS_RUN", "connection", None, None, result)
    await db.commit()
    return result

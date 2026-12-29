"""
Water and Trade Licences (SRS TRL-FR-018): a licensed trade in a building whose water is still billed as a home. The officer changes the category through the
module's own application; nothing is changed from here.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_read_db
from app.db.trl_models import TrlEstablishment, TrlTradeCategory
from app.db.trl_more_models import TrlEnterprise
from app.db.water_models import WaterConnection
from .common import WaterAPIRoute, WaterContext, page, paginate, ward_maps, water_context

router = APIRouter(route_class=WaterAPIRoute)
HOME = "DOMESTIC"


def _billed_as_home(tenant_id: str):
    """Running connections billed as homes, on a property with a licensed trade other than a business run from home."""
    E, C = TrlEstablishment, WaterConnection
    from_home = select(TrlEnterprise.establishment_id).where(TrlEnterprise.tenant_id == tenant_id, TrlEnterprise.kind == "HOME_BASED", TrlEnterprise.establishment_id.isnot(None))
    return (E.tenant_id == tenant_id, C.tenant_id == tenant_id, C.upin == E.property_upin, E.status.in_(("IN_FORCE", "SUSPENDED")), C.category_code == HOME, C.status == "ACTIVE", E.id.notin_(from_home))


async def trade_changed(db: AsyncSession, est: TrlEstablishment, live: bool) -> str:
    """What Water makes of a licence that was issued, changed or ended."""
    if not est.property_upin:
        return "Not matched to a property."
    rows = (await db.execute(select(WaterConnection.consumer_no, WaterConnection.category_code).where(WaterConnection.tenant_id == est.tenant_id, WaterConnection.upin == est.property_upin, WaterConnection.status == "ACTIVE"))).all()
    if not rows:
        return "No water connection at this property."
    homes = [n for n, c in rows if c == HOME]
    if live and homes and await db.scalar(select(func.count(WaterConnection.id)).select_from(WaterConnection, TrlEstablishment).where(*_billed_as_home(est.tenant_id), TrlEstablishment.id == est.id)):
        return f"{', '.join(homes[:3])} is billed as a home; Water's officer has it on the list."
    return f"{rows[0][0]} is already billed as it should be." if live else "Water no longer lists this trade."


@router.get("/trade-checks")
async def trades_on_home_connections(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                                     ctx: WaterContext = Depends(water_context), db: AsyncSession = Depends(get_read_db)):
    """Connections billed as homes where a trade is licensed: change the category, or leave it if the trade uses no water of its own."""
    ctx.require("connection.view")
    E, C, T = TrlEstablishment, WaterConnection, TrlTradeCategory
    stmt = select(C, E, T.name).select_from(C).join(E, E.property_upin == C.upin).join(T, T.id == E.category_id).where(*_billed_as_home(ctx.tenant_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.consumer_no.ilike(like), C.consumer_name.ilike(like), E.name.ilike(like), E.licence_no.ilike(like), C.upin.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(C.consumer_no, E.licence_no), skip, limit)
    wards, _ = await ward_maps(db, ctx.tenant_id)
    return page([{"consumerNo": c.consumer_no, "consumerName": c.consumer_name, "address": c.address, "wardNumber": wards.get(c.ward_id, {}).get("wardNumber"), "upin": c.upin,
                  "licenceNo": e.licence_no, "trade": e.name, "category": kind, "areaSqft": e.area_sqft} for c, e, kind in rows], total, skip, limit)

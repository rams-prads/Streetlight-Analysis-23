"""
Demo helper: gives the demo citizen one licence that has not been renewed, so the renewal can be paid on screen.

Run it again after a rehearsal: once the last one is paid, the next run adds a fresh one. It only adds records, refuses any
database but the local SQLite file, and does nothing while an unpaid one is already waiting.

    cd backend/services/core_service
    .venv/Scripts/python.exe scripts/demo_renewal.py
"""
import asyncio
import datetime
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./local-dev.db")

from sqlalchemy import func, select  # noqa: E402

from app.api.v1.trl.licensing import road_from_address  # noqa: E402
from app.core.module_kit import dumps, loads, today  # noqa: E402
from app.core.trl_calc import licence_year_of, work_out, working_json, year_end, year_label, year_start  # noqa: E402
from app.db.ptx_models import PtxCitizenLink, PtxProperty  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.db.trl_models import (TrlCitizenLink, TrlCounter, TrlEstablishment, TrlFeeSchedule, TrlLicenceYear,  # noqa: E402
                               TrlTradeCategory, TrlTradeClass)
from app.db.trl_seed_desk import CITIZEN, TENANT  # noqa: E402

NAMES = ("Venkateshwara Cloth House", "Venkateshwara Sarees", "Venkateshwara Readymades", "Venkateshwara Silks")
AREA, ROAD_WIDTH = 560, 24


async def main() -> None:
    if not os.environ["DATABASE_URL"].startswith("sqlite"):
        raise SystemExit("This adds sample data, so it runs on the local SQLite database only.")
    async with AsyncSessionLocal() as db:
        mine = (await db.execute(select(TrlEstablishment).join(TrlCitizenLink, TrlCitizenLink.establishment_id == TrlEstablishment.id)
                                 .where(TrlCitizenLink.tenant_id == TENANT, func.lower(TrlCitizenLink.username) == CITIZEN))).scalars().all()
        waiting = next((e for e in mine if e.status == "NOT_RENEWED"), None)
        if waiting:
            print(f"Ready already: {waiting.name} ({waiting.licence_no}) is waiting to be renewed. Nothing added.")
            return

        link = (await db.execute(select(PtxCitizenLink).where(PtxCitizenLink.tenant_id == TENANT, func.lower(PtxCitizenLink.username) == CITIZEN,
                                                              PtxCitizenLink.relation == "OWN"))).scalars().all()
        cloth = await db.scalar(select(TrlTradeCategory).where(TrlTradeCategory.tenant_id == TENANT, TrlTradeCategory.code == "textile"))
        counter = await db.scalar(select(TrlCounter).where(TrlCounter.tenant_id == TENANT, TrlCounter.name == "licence"))
        if not link or not cloth or counter is None:
            raise SystemExit("The sample data is not there yet. Start the app once (start.bat), then run this again.")
        trade_class = await db.scalar(select(TrlTradeClass).where(TrlTradeClass.tenant_id == TENANT, TrlTradeClass.code == cloth.class_code))
        schedules = (await db.execute(select(TrlFeeSchedule).where(TrlFeeSchedule.tenant_id == TENANT)
                                      .order_by(TrlFeeSchedule.effective_from))).scalars().all()
        home = await db.get(PtxProperty, link[-1].property_id)
        year = licence_year_of(today())
        used_names = {e.name for e in mine}
        name = next((n for n in NAMES if n not in used_names), f"{NAMES[0]} {counter.value + 1}")

        counter.value += 1
        shop = TrlEstablishment(tenant_id=TENANT, licence_no=f"TL-{counter.value}", name=name, owner_name="K. Venkateshwarlu",
                                owner_mobile=link[0].mobile_number, category_id=cloth.id, ward_id=home.ward_id, door_no=home.door_no,
                                road_name=road_from_address(home), road_width_ft=ROAD_WIDTH, area_sqft=AREA, ptx_property_id=home.id,
                                property_upin=home.upin, status="NOT_RENEWED", first_year=year - 3, valid_to=year_end(year - 1))
        db.add(shop)
        await db.flush()

        # three years paid on time, this year not paid
        for y in range(year - 3, year + 1):
            schedule = [s for s in schedules if s.effective_from <= year_start(y)][-1]
            fee = work_out(loads(schedule.rules_json, {}), trade_class.basis, trade_class.code, area=AREA, width=ROAD_WIDTH, units=0)
            row = TrlLicenceYear(tenant_id=TENANT, establishment_id=shop.id, year=y, fee=fee["total"], late_percent=0, late_fee=0,
                                 schedule_id=schedule.id, working_json=dumps(working_json(fee)))
            if y == year:
                row.outcome, row.paid = "NOT_RENEWED", 0
            else:
                prefix = f"TLR/{year_label(y)}/"
                used = (await db.execute(select(TrlLicenceYear.receipt_no).where(TrlLicenceYear.tenant_id == TENANT,
                                                                                 TrlLicenceYear.receipt_no.like(f"{prefix}%")))).scalars().all()
                row.receipt_no = f"{prefix}{max((int(n[len(prefix):]) for n in used if n and n[len(prefix):].isdigit()), default=0) + 1:06d}"
                row.outcome, row.paid, row.pay_mode = "NEW" if y == year - 3 else "ON_TIME", fee["total"], "UPI"
                row.paid_on = year_start(y) - datetime.timedelta(days=12)
            db.add(row)
            await db.flush()

        db.add(TrlCitizenLink(tenant_id=TENANT, username=CITIZEN, establishment_id=shop.id, how="APPLIED"))
        await db.commit()
        print(f"Added {shop.name} ({shop.licence_no}). Sign in as {CITIZEN}, open My licences and press Renew.")


if __name__ == "__main__":
    asyncio.run(main())

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.redis import redis_client
from app.db.session import engine, Base, AsyncSessionLocal
from app.db.dev_schema import ensure_local_schema, report_schema_drift
from app.db.brand_rename import rename_legacy_brand
from app.db.seed import seed_bootstrap_admin, seed_initial_data
from app.api.v1.properties import router as properties_router
from app.api.v1.boundaries import router as boundaries_router
from app.api.v1.auth import router as auth_router
from app.api.v1.tenants import router as tenants_router
from app.api.v1.water import router as water_router
from app.db.water_seed import seed_water_data
from app.api.v1.ptx import router as ptx_router
from app.db.ptx_more_seed import seed_ptx_more
from app.db.ptx_seed import seed_ptx_data
from app.api.v1.gis import router as gis_router
from app.db.gis_seed import seed_gis_data
from app.db.water_network_seed import seed_water_network
from app.db.water_service_seed import seed_water_service
from app.api.v1.fin import router as fin_router
from app.db.fin_seed import seed_fin_data
from app.api.v1.trl import router as trl_router
from app.db.trl_seed import seed_city_layers, seed_trl_data, seed_trl_places
from app.db.trl_seed_vending import seed_vending_map
from app.api.v1.fin.nightly import post_every_night
from app.api.v1.grv import router as grv_router
from app.db.grv_seed import seed_grv_data
from app.api.v1.fnc import router as fnc_router
from app.db.fnc_seed import seed_fnc_data
from app.api.v1.bpm import router as bpm_router
from app.db.bpm_seed import seed_bpm_data
from app.api.v1.tpl import router as tpl_router
from app.api.v1.inv import router as inv_router
from app.api.v1.uch import router as uch_router
from app.db.tpl_seed import seed_tpl_data
from app.db.inv_seed import seed_inv_data
from app.db.uch_seed import seed_uch_data

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("urban-core")

async def _grievance_jobs() -> None:
    """Every few minutes (GRV_JOB_INTERVAL_SECONDS, 600 by default): escalate late complaints and close fixed ones nobody rated."""
    from sqlalchemy import select
    from app.api.v1.grv.tickets import run_jobs
    from app.db.grv_models import GrvDepartment
    interval = max(60, int(os.getenv("GRV_JOB_INTERVAL_SECONDS", "600")))
    while True:
        await asyncio.sleep(interval)
        try:
            async with AsyncSessionLocal() as session:
                tenants = (await session.execute(select(GrvDepartment.tenant_id).distinct())).scalars().all()
                for tenant in tenants:
                    result = await run_jobs(session, tenant)
                    if result["escalated"] or result["closed"]:
                        logger.info("Grievance jobs for %s: %s", tenant, result)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Grievance jobs failed; trying again next time.")


async def _bpm_jobs() -> None:
    """Every 10 minutes: NOCs a silent department is taken to have given, reminders to late ones, TS-bPASS deemed approval for applications not decided
    within 21 days, Fire NOCs whose building has its property number now, and rainwater certificates for Property Tax."""
    from sqlalchemy import select
    from app.api.v1.bpm import grant_deemed, noc_clock, tell_property_tax
    from app.api.v1.fnc import find_properties
    from app.db.bpm_models import BpmSetting
    while True:
        await asyncio.sleep(600)
        try:
            async with AsyncSessionLocal() as session:
                for tenant in (await session.execute(select(BpmSetting.tenant_id).distinct())).scalars().all():
                    await noc_clock(session, tenant)
                    await find_properties(session, tenant)
                    await tell_property_tax(session, tenant)
                    n = await grant_deemed(session, tenant)
                    if n:
                        logger.info("Building Permissions: %s deemed approvals for %s", n, tenant)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Building Permissions jobs failed; trying again next time.")


async def _user_charge_jobs() -> None:
    """Every six hours: accounts brought up to date with the registers, reminders sent, and bookings and permits nobody paid for let go."""
    from sqlalchemy import select
    from app.api.v1.uch.common import system_context
    from app.api.v1.uch.oversight import daily
    from app.db.uch_models import UchCategory
    while True:
        await asyncio.sleep(6 * 3600)
        try:
            async with AsyncSessionLocal() as session:
                tenants = (await session.execute(select(UchCategory.tenant_id).distinct())).scalars().all()
                for tenant in tenants:
                    logger.info("User charge jobs for %s: %s", tenant, await daily(session, system_context(tenant)))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("User charge jobs failed; trying again next time.")


async def _town_planning_jobs() -> None:
    """Every six hours: plans and rules whose day has come, lapsed permissions, reminders, and notices nobody answered."""
    from sqlalchemy import select
    from app.api.v1.tpl.common import system_context
    from app.api.v1.tpl.jobs import daily
    from app.db.tpl_models import TplPlan
    while True:
        await asyncio.sleep(6 * 3600)
        try:
            async with AsyncSessionLocal() as session:
                tenants = (await session.execute(select(TplPlan.tenant_id).distinct())).scalars().all()
                for tenant in tenants:
                    logger.info("Town planning jobs for %s: %s", tenant, await daily(session, system_context(tenant)))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Town planning jobs failed; trying again next time.")


async def _stores_jobs() -> None:
    """Every six hours: expired stock, late deliveries and transfers, tools and gear due, and the voucher for what was used."""
    from sqlalchemy import select
    from app.api.v1.inv.common import system_context
    from app.api.v1.inv.jobs import daily
    from app.db.inv_models import InvStore
    while True:
        await asyncio.sleep(6 * 3600)
        try:
            async with AsyncSessionLocal() as session:
                tenants = (await session.execute(select(InvStore.tenant_id).distinct())).scalars().all()
                for tenant in tenants:
                    logger.info("Stores jobs for %s: %s", tenant, await daily(session, system_context(tenant)))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Stores jobs failed; trying again next time.")


async def _fire_jobs() -> None:
    """Every six hours: the register of buildings kept whole, ratings and visits moved on, and owners reminded before their NOC ends."""
    from sqlalchemy import select
    from app.api.v1.fnc import daily
    from app.db.fnc_models import FncSetting
    while True:
        await asyncio.sleep(6 * 3600)
        try:
            async with AsyncSessionLocal() as session:
                for tenant in (await session.execute(select(FncSetting.tenant_id).distinct())).scalars().all():
                    logger.info("Fire NOC jobs for %s: %s", tenant, await daily(session, tenant))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Fire NOC jobs failed; trying again next time.")


async def _trade_jobs() -> None:
    """Every six hours: licences renewed or ended with their year, reminders before the last day, and other modules told again of what still waits."""
    from sqlalchemy import select
    from app.api.v1.trl import daily
    from app.db.trl_models import TrlEstablishment
    while True:
        await asyncio.sleep(6 * 3600)
        try:
            async with AsyncSessionLocal() as session:
                for tenant in (await session.execute(select(TrlEstablishment.tenant_id).distinct())).scalars().all():
                    logger.info("Trade Licences jobs for %s: %s", tenant, await daily(session, tenant))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Trade Licences jobs failed; trying again next time.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing Urban Core Service...")
    # Connect Redis
    await redis_client.connect()
    
    # A local SQLite file left by older code is set aside and rebuilt, so start-up never half-works on a stale schema
    ensure_local_schema(settings.write_db_url, Base.metadata)

    # Auto-create tables (for rapid development/docker start)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # create_all never adds a column to a table that exists: name any the database still lacks (PostgreSQL)
            await conn.run_sync(report_schema_drift, Base.metadata)
            await conn.run_sync(rename_legacy_brand, Base.metadata)

        # Seed default GWMC data
        async with AsyncSessionLocal() as session:
            await seed_initial_data(session)
            await seed_bootstrap_admin(session)
    except Exception as e:
        logger.warning(f"Database bootstrap warning: {e}")

    # Module 2 (Water) reference/demo data, in its own session so it never affects the core seed
    try:
        async with AsyncSessionLocal() as session:
            await seed_water_data(session)
    except Exception:
        logger.exception("Water module seed failed; the rest of the service continues.")

    # Module 1 (Property Tax) reference/demo data, in its own session for the same reason
    try:
        async with AsyncSessionLocal() as session:
            await seed_ptx_data(session)
    except Exception:
        logger.exception("Property tax module seed failed; the rest of the service continues.")

    # Module 4 (Finance): the 30 processes always; sample chart and demo books in development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_fin_data(session)
    except Exception:
        logger.exception("Finance module seed failed; the rest of the service continues.")

    # Module 5 (Trade Licences): the 26 processes always; sample fee rules and register in development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_trl_data(session)
    except Exception:
        logger.exception("Trade licence module seed failed; the rest of the service continues.")

    # City Map: approximate outlines drawn from the records above, until the city imports surveyed shapes
    try:
        async with AsyncSessionLocal() as session:
            await seed_gis_data(session)
    except Exception:
        logger.exception("City Map outline seed failed; the rest of the service continues.")

    # Water's demo network (pressure zones, DMAs, pipes, hydrants), drawn around the demo connections; development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_water_network(session)
    except Exception:
        logger.exception("Water demo network seed failed; the rest of the service continues.")

    # Sewerage, a building, a temporary connection and the like, on the demo connections; development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_water_service(session)
    except Exception:
        logger.exception("Water demo services seed failed; the rest of the service continues.")

    # Trade licences on the map: sample positions for demo trades with no property plot, once the ward outlines exist
    try:
        async with AsyncSessionLocal() as session:
            await seed_trl_places(session)
    except Exception:
        logger.exception("Trade licence sample positions failed; the rest of the service continues.")

    # City layers for the demo: roads and widths, land use, schools
    try:
        async with AsyncSessionLocal() as session:
            await seed_city_layers(session)
    except Exception:
        logger.exception("City layer sample failed; the rest of the service continues.")

    # Property Tax's later features: sample notices, disputes, reliefs, flats and numbers, once the sample roads are on the map; development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_ptx_more(session)
    except Exception:
        logger.exception("Property tax sample notices and records failed; the rest of the service continues.")

    # Street vending on the map: sample outlines and spots along each demo zone's road
    try:
        async with AsyncSessionLocal() as session:
            await seed_vending_map(session)
    except Exception:
        logger.exception("Street vending map sample failed; the rest of the service continues.")

    nightly = asyncio.create_task(post_every_night())
    # Module 3 (Grievance) departments, complaint kinds and time limits, after the map so a demo complaint finds its ward
    try:
        async with AsyncSessionLocal() as session:
            await seed_grv_data(session)
    except Exception:
        logger.exception("Grievance module seed failed; the rest of the service continues.")

    # Module 6 (User Charges): its processes always; sample rates, accounts, places and bookings in development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_uch_data(session)
    except Exception:
        logger.exception("User charges module seed failed; the rest of the service continues.")

    # Fire NOC rules (and demo applications in development)
    try:
        async with AsyncSessionLocal() as session:
            await seed_fnc_data(session)
    except Exception:
        logger.exception("Fire NOC seed failed; the rest of the service continues.")

    # Building Permissions rules (and demo applications in development)
    try:
        async with AsyncSessionLocal() as session:
            await seed_bpm_data(session)
    except Exception:
        logger.exception("Building Permissions seed failed; the rest of the service continues.")

    # Module 13 (Town Planning): its processes and the first set of building rules; a sample plan, protected areas and applications in development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_tpl_data(session)
    except Exception:
        logger.exception("Town planning module seed failed; the rest of the service continues.")

    # Module 17 (Inventory & Stores): its processes; sample stores, items and stock in development only
    try:
        async with AsyncSessionLocal() as session:
            await seed_inv_data(session)
    except Exception:
        logger.exception("Inventory module seed failed; the rest of the service continues.")

    # Late complaints move up their department's chain without anyone pressing a button (GRV-G15)
    grv_jobs = asyncio.create_task(_grievance_jobs()) if os.getenv("GRV_AUTO_JOBS", "1") != "0" else None
    bpm_jobs = asyncio.create_task(_bpm_jobs()) if os.getenv("BPM_AUTO_JOBS", "1") != "0" else None
    uch_jobs = asyncio.create_task(_user_charge_jobs()) if os.getenv("UCH_AUTO_JOBS", "1") != "0" else None
    tpl_jobs = asyncio.create_task(_town_planning_jobs()) if os.getenv("TPL_AUTO_JOBS", "1") != "0" else None
    inv_jobs = asyncio.create_task(_stores_jobs()) if os.getenv("INV_AUTO_JOBS", "1") != "0" else None
    fnc_jobs = asyncio.create_task(_fire_jobs()) if os.getenv("FNC_AUTO_JOBS", "1") != "0" else None

    trl_jobs = asyncio.create_task(_trade_jobs()) if os.getenv("TRL_AUTO_JOBS", "1") != "0" else None

    yield

    if trl_jobs:
        trl_jobs.cancel()
    if grv_jobs:
        grv_jobs.cancel()
    if bpm_jobs:
        bpm_jobs.cancel()
    if uch_jobs:
        uch_jobs.cancel()
    if tpl_jobs:
        tpl_jobs.cancel()
    if inv_jobs:
        inv_jobs.cancel()
    if fnc_jobs:
        fnc_jobs.cancel()

    # Cleanup
    nightly.cancel()
    await redis_client.close()
    await engine.dispose()
    logger.info("Urban Core Service shutdown complete.")

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# CORS
# Only the console's own origins (CORS_ORIGINS) may call with a token; "*" with credentials let any site do it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.api.v1.admin import router as admin_router
from app.api.v1.ulbs import router as ulbs_router
from app.api.v1.tenant_lifecycle import router as tenant_lifecycle_router
from app.api.v1.modules import router as modules_router
from app.api.v1.subscriptions import router as subscriptions_router
from app.api.v1.delegation import router as delegation_router
from app.api.v1.iam import router as iam_router
from app.api.v1.iam_permissions import router as iam_permissions_router
from app.api.v1.security import router as security_router
from app.api.v1.audit_vault import router as audit_vault_router
from app.api.v1.fleet import router as fleet_router
from app.api.v1.backup_dr import router as backup_dr_router

# Include Routers
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(tenants_router, prefix=settings.API_V1_STR)
app.include_router(ulbs_router, prefix=settings.API_V1_STR)
app.include_router(tenant_lifecycle_router, prefix=settings.API_V1_STR)
app.include_router(subscriptions_router, prefix=settings.API_V1_STR)
app.include_router(delegation_router, prefix=settings.API_V1_STR)
app.include_router(modules_router, prefix=settings.API_V1_STR)
app.include_router(iam_router, prefix=settings.API_V1_STR)
app.include_router(iam_permissions_router, prefix=settings.API_V1_STR)
app.include_router(security_router, prefix=settings.API_V1_STR)
app.include_router(audit_vault_router, prefix=settings.API_V1_STR)
app.include_router(fleet_router, prefix=settings.API_V1_STR)
app.include_router(backup_dr_router, prefix=settings.API_V1_STR)
app.include_router(properties_router, prefix=settings.API_V1_STR)
app.include_router(boundaries_router, prefix=settings.API_V1_STR)
app.include_router(admin_router, prefix=settings.API_V1_STR)
app.include_router(water_router, prefix=settings.API_V1_STR)
app.include_router(ptx_router, prefix=settings.API_V1_STR)
app.include_router(gis_router, prefix=settings.API_V1_STR)
app.include_router(fin_router, prefix=settings.API_V1_STR)
app.include_router(trl_router, prefix=settings.API_V1_STR)
app.include_router(grv_router, prefix=settings.API_V1_STR)
app.include_router(fnc_router, prefix=settings.API_V1_STR)
app.include_router(bpm_router, prefix=settings.API_V1_STR)
app.include_router(uch_router, prefix=settings.API_V1_STR)
app.include_router(tpl_router, prefix=settings.API_V1_STR)
app.include_router(inv_router, prefix=settings.API_V1_STR)

@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "UP",
        "service": "urban-core-service",
        "tenant": settings.DEFAULT_TENANT_ID,
        "environment": settings.ENVIRONMENT
    }

"""
Module 5 (TRL) - Trade Licences API, mounted at /api/v1/trl.

Phase 1 (register and fees): fee classes, trades, fee schedules with the date each takes effect, a calculator for any
trade's fee (TRL-T05), and the establishment register with one record per trade that other departments read (TRL-T18).
Phase 2 (apply, decide, issue): the trader's portal, the licensing desk, payment and the licence certificate, the public
check, and the money ledger Finance posts (TRL-T01 to T04, T16, T17, T19, T21).
Phase 3 (renewals and changes): the renewal season and its notices, renewing online and at the counter with the day-end close,
changing, moving and closing a licence, and show-cause and revision cases heard by the Commissioner (TRL-T06 to T11, T15).
Phase 4 (field and compliance): risk-based inspections and the inspector's field checklist, places that may be trading
without a licence matched from other records, and the monthly verification drive (TRL-T12 to T14).
Phase 5 (street vending): the survey and the Town Vending Committee, zones and the lottery, certificates of vending with ID
cards, food trucks and night markets, and enforcement with fines, seized goods, moves and disputes (TRL-T22 to T26).
Phase 6 (oversight): the Commissioner's home and reports of the licensed share by ward, trade and road width (TRL-T20).
After the phases: what other modules are told of each licence (publish), years ahead and self-renewal (ahead), enterprises and the state
single window (enterprise), the vending survey, committee, charter and audits (vend_more), and what runs each night (jobs).
On the map (GIS phases G1, G2, G4 and G5): where each trade stands, drives picked on the map and what is near an officer, an
inspector's route for the day and proof that a visit was made at the place; the layers live on the City Map (app/api/v1/gis).
"""
from fastapi import APIRouter

from .jobs import daily  # noqa: F401

from . import ahead, enterprise, jobs, publish, vend_more
from . import applications, cases, changes, fees, field, gaps, oversight, places, portal, public, register, renewals, unlicensed, vending, vending_map, visits

router = APIRouter(prefix="/trl")
router.include_router(publish.router, tags=["Trade Licences - Told to other modules"])
router.include_router(ahead.router, tags=["Trade Licences - Years ahead and options"])
router.include_router(enterprise.router, tags=["Trade Licences - Enterprises and the single window"])
router.include_router(jobs.router, tags=["Trade Licences - Nightly work"])
router.include_router(register.router, tags=["Trade Licences - Register"])
router.include_router(fees.router, tags=["Trade Licences - Fees"])
router.include_router(applications.router, tags=["Trade Licences - Applications"])
router.include_router(portal.router, tags=["Trade Licences - Trader portal"])
router.include_router(public.router, tags=["Trade Licences - Check a licence"])
router.include_router(renewals.router, tags=["Trade Licences - Renewals"])
router.include_router(changes.router, tags=["Trade Licences - Trader portal"])
router.include_router(cases.router, tags=["Trade Licences - Hearings"])
# before the inspections routes, whose /inspections/{visit_id} would otherwise take /inspections/day-plan
router.include_router(visits.router, tags=["Trade Licences - Planned and proven visits"])
router.include_router(field.router, tags=["Trade Licences - Inspections"])
router.include_router(unlicensed.router, tags=["Trade Licences - Unlicensed trades"])
router.include_router(vend_more.router, tags=["Trade Licences - Vending survey, committee and charter"])
router.include_router(vending.router, tags=["Trade Licences - Street vending"])
router.include_router(vending_map.router, tags=["Trade Licences - Vending zones on the map"])
router.include_router(oversight.router, tags=["Trade Licences - Reports"])
router.include_router(places.router, tags=["Trade Licences - On the map"])
router.include_router(gaps.router, tags=["Trade Licences - Unlicensed and expired"])

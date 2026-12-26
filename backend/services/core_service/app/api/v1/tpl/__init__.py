"""
Module 13 (TPL) - Town Planning: the master plan and building rules, plot checks, planning applications, layouts, enforcement, road widening, development
rights, hoardings, towers, street names and the public pages (SRS TPL-FR-001 to 024).
"""
from fastapi import APIRouter

# the order the kinds of application are offered in is the order they are brought in here
from . import activity, cases, check, handoff, money, objections, oversight, plans, protected, recheck, rules, uploads, visits  # noqa: F401
from . import certificates, landuse, layouts, plots, lrs, brs, adverts, towers, streets, enforce, drives, roads, tdr, link_bpm, report, wards, public  # noqa: F401, E402, I001

router = APIRouter(prefix="/tpl", tags=["Town Planning (Module 13)"])
for part in (plans, objections, rules, protected, recheck, check, cases, visits, money, uploads, oversight, activity, handoff, landuse, layouts, lrs, adverts, streets, enforce, drives, roads, tdr, report, wards, public):
    router.include_router(part.router)

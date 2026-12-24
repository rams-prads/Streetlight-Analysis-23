"""
Module 13 (TPL) - Town Planning: the master plan and building rules, plot checks, planning applications, layouts, enforcement, road widening, development
rights, hoardings, towers, street names and the public pages (SRS TPL-FR-001 to 024).
"""
from fastapi import APIRouter

from . import activity, cases, certificates, check, money, objections, oversight, plans, protected, recheck, rules, uploads, visits  # noqa: F401

router = APIRouter(prefix="/tpl", tags=["Town Planning (Module 13)"])
for part in (plans, objections, rules, protected, recheck, check, cases, visits, money, uploads, oversight, activity):
    router.include_router(part.router)

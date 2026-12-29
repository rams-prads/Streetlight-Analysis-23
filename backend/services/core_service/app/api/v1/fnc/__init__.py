"""Fire NOC (module FNC). What other modules use is named here; the pages are in the files beside this one."""
from fastapi import APIRouter

from . import audits, desk, enforce, files, findings, fires, mapping, oversight, plan, register, renewals, trades, visits
from .jobs import daily  # noqa: F401
from .link import find_properties  # noqa: F401
from .money import book
from .trades import fire_state, fire_stop  # noqa: F401
from .rules import DEFAULT_SETTINGS, Ctx, checklist_for, fee_for, fnc_ctx, grade, settings_of, utcnow  # noqa: F401

router = APIRouter(prefix="/fnc", tags=["Fire NOC"])
for part in (plan, files, renewals, register, visits, findings, audits, enforce, fires, mapping, trades, oversight, desk):
    router.include_router(part.router)
router.include_router(book.router(fnc_ctx))

"""Building Permissions (module BPM). What other modules use is named here; the pages are in the files beside this one."""
from fastapi import APIRouter

from . import desk, files, nocs, replies, works
from .money import book
from .nocs import fire_answer, noc_clock  # noqa: F401
from .rules import DEFAULT_SETTINGS, add_event, bpm_ctx, fees_for, grant_deemed, nocs_for, plan_check, planning_changed, route_for, utcnow  # noqa: F401

router = APIRouter(prefix="/bpm", tags=["Building Permissions"])
for part in (nocs, replies, works, files, desk):
    router.include_router(part.router)
router.include_router(book.router(bpm_ctx))

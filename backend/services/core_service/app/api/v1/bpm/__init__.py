"""Building Permissions (module BPM). What other modules use is named here; the pages are in the files beside this one."""
from fastapi import APIRouter

from . import changes, desk, drawings, files, nocs, oversight, people, rain, replies, surveys, trees, visits, works
from .money import book
from .nocs import fire_answer, noc_clock  # noqa: F401
from .people import rera_stop  # noqa: F401
from .rain import rain_of, tell_property_tax  # noqa: F401
from .rules import DEFAULT_SETTINGS, add_event, bpm_ctx, fees_for, grant_deemed, nocs_for, plan_check, planning_changed, route_for, utcnow  # noqa: F401

router = APIRouter(prefix="/bpm", tags=["Building Permissions"])
for part in (nocs, replies, works, files, people, visits, changes, rain, trees, drawings, surveys, oversight, desk):
    router.include_router(part.router)
router.include_router(book.router(bpm_ctx))

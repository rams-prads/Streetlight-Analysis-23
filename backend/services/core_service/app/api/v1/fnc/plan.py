"""
The fire plan of a building, block by block, checked by itself against the city's figures from Part 4 of the National Building Code (SRS FNC-FR-003): exits,
travel distance, staircases, refuge areas, fire lift, hydrants, sprinklers, alarms and the way in for a fire tender. One NOC covers every block of a
project. Also which systems are tried live before a final NOC (FNC-FR-004).
"""
import json
import math
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, conflict, utcnow
from app.db.fnc_models import FncApplication
from app.db.fnc_work_models import FncDetail
from app.db.session import get_write_db
from app.schemas.auth import CamelModel

from .rules import Ctx, add_event, describe, fee_for, fnc_ctx, get_app, grade, settings_of

router = APIRouter()


def _of(table: Dict[str, Any], occupancy: str) -> float:
    return float(table.get(occupancy, table["default"]))


def needs(s: Dict[str, Any], occupancy: str, height_m: float, built_up: float) -> Dict[str, bool]:
    """Which systems a building of this kind and size must have."""
    n = s["nbc"]
    sp, al = n["sprinklers"], n["alarm"]
    from_sqm = sp["fromSqm"].get(occupancy)
    return {"REFUGE": height_m > n["refuge"]["aboveM"], "FIRE_LIFT": height_m >= n["fireLiftFromM"], "HYDRANT": height_m >= n["hydrantFromM"],
            "SPRINKLERS": height_m >= _of(sp["fromHeightM"], occupancy) or (from_sqm is not None and built_up >= from_sqm), "ALARM": height_m >= al["fromHeightM"] or occupancy in al["always"]}


def plan_rows(s: Dict[str, Any], occupancy: str, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every rule against what the plan shows: OK, SHORT (too little) or MISSING (not given)."""
    n, out = s["nbc"], []

    def row(block: Optional[str], code: str, en: str, required: str, given: Any, ok: Optional[bool], unit: str = "") -> None:
        shown = "Not given" if given is None else ("Yes" if given else "No") if isinstance(given, bool) else f"{given:g}{unit}"
        out.append({"block": block, "code": code, "en": en, "required": required, "proposed": shown, "state": "MISSING" if given is None else "OK" if ok else "SHORT"})

    def least(block: Optional[str], code: str, en: str, want: float, given: Optional[float], unit: str = "") -> None:
        row(block, code, en, f"{want:g}{unit} or more", given, given is not None and given >= want, unit)

    for b in plan["blocks"]:
        name, height = b["name"], b["heightM"]
        must = needs(s, occupancy, height, b["builtUpSqm"])
        least(name, "EXITS", "Ways out of each floor", n["exits"], b.get("exits"))
        st = n["stairs"]
        least(name, "STAIRS", "Staircases", st["min"] if height >= st["fromHeightM"] or b["floorSqm"] > st["fromFloorSqm"] else st["otherwise"], b.get("staircases"))
        least(name, "STAIR_WIDTH", "Width of each staircase", _of(n["stairWidthM"], occupancy), b.get("stairWidthM"), " m")
        limit = _of(n["travelM"], occupancy) * (float(n["travelWithSprinklers"]) if b.get("sprinklers") else 1)
        far = b.get("travelM")
        row(name, "TRAVEL", "Farthest walk to a way out", f"{limit:g} m or less" + (" (with sprinklers)" if b.get("sprinklers") else ""), far, far is not None and far <= limit, " m")
        if must["REFUGE"]:
            r = n["refuge"]
            least(name, "REFUGE", f"Refuge areas (one above {r['aboveM']:g} m, then every {r['everyM']:g} m)", math.floor((height - r["aboveM"]) / r["everyM"]) + 1, b.get("refugeAreas"))
        if must["FIRE_LIFT"]:
            least(name, "FIRE_LIFT", "Fire lifts", 1, b.get("fireLifts"))
        for code, en, key in (("HYDRANT", "Hydrant line on every floor", "hydrants"), ("SPRINKLERS", "Sprinklers", "sprinklers"), ("ALARM", "Fire alarm", "alarms")):
            if must[code]:
                row(name, code, en, "Needed", b.get(key), bool(b.get(key)))
    a, tallest, site = n["access"], max(b["heightM"] for b in plan["blocks"]), plan.get("site") or {}
    if tallest >= a["fromHeightM"]:
        for code, en, want, key in (("ROAD", "Road in front, for the fire tender", a["roadM"], "roadWidthM"), ("GATE", "Width of the gate", a["gateM"], "gateWidthM"), ("DRIVEWAY", "Way around the building", a["drivewayM"], "drivewayM"),
                                    ("TURNING", "Turning circle of the tender", a["turningM"], "turningRadiusM")):
            least(None, code, en, want, site.get(key), " m")
    return out


def tests_for(s: Dict[str, Any], a: FncApplication) -> List[Dict[str, Any]]:
    """The systems tried in front of the inspector before the final NOC of this building."""
    must, height = needs(s, a.occupancy, float(a.height_m or 0), float(a.built_up_sqm or 0)), float(a.height_m or 0)
    return [t for t in s["liveTests"] if (must[t["needs"]] if t.get("needs") else height >= float(t["fromHeightM"]))]


def read_tests(s: Dict[str, Any], a: FncApplication, given: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """What the inspector noted for each system. Where the test has a least reading, the reading decides."""
    out = {}
    for t in tests_for(s, a):
        x = given.get(t["code"])
        if x is None:
            raise bad_request(f"Note the test of: {t['en']}.")
        if t.get("least") is not None:
            if x.reading is None:
                raise bad_request(f"Give the reading for: {t['en']}.")
            out[t["code"]] = {"ok": x.reading >= float(t["least"]), "reading": x.reading}
        else:
            out[t["code"]] = {"ok": x.ok, "reading": x.reading}
    return out


class BlockIn(CamelModel):
    name: str = Field(min_length=1, max_length=60)
    height_m: float = Field(gt=0, le=300)
    floors: int = Field(ge=1, le=120)
    built_up_sqm: float = Field(gt=0, le=1_000_000)
    floor_sqm: float = Field(gt=0, le=200_000)  # the largest floor
    exits: Optional[int] = Field(None, ge=0, le=100)
    staircases: Optional[int] = Field(None, ge=0, le=100)
    stair_width_m: Optional[float] = Field(None, ge=0, le=20)
    travel_m: Optional[float] = Field(None, ge=0, le=500)
    refuge_areas: Optional[int] = Field(None, ge=0, le=50)
    fire_lifts: Optional[int] = Field(None, ge=0, le=50)
    hydrants: Optional[bool] = None
    sprinklers: Optional[bool] = None
    alarms: Optional[bool] = None


class SiteIn(CamelModel):
    road_width_m: Optional[float] = Field(None, ge=0, le=200)
    gate_width_m: Optional[float] = Field(None, ge=0, le=100)
    driveway_m: Optional[float] = Field(None, ge=0, le=100)
    turning_radius_m: Optional[float] = Field(None, ge=0, le=100)


class PlanIn(CamelModel):
    site: SiteIn = Field(default_factory=SiteIn)
    blocks: List[BlockIn] = Field(min_length=1, max_length=40)


async def detail_row(db: AsyncSession, a: FncApplication) -> FncDetail:
    d = await db.get(FncDetail, (a.tenant_id, a.app_no))
    if d is None:
        d = FncDetail(tenant_id=a.tenant_id, app_no=a.app_no)
        db.add(d)
    return d


@router.post("/plan-check")
async def try_plan(p: PlanIn, occupancy: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The same check before anything is sent."""
    s = await settings_of(db, ctx.tenant_id)
    if not any(o["code"] == occupancy for o in s["occupancies"]):
        raise bad_request("Choose the kind of building.")
    rows = plan_rows(s, occupancy, p.model_dump(by_alias=True))
    return {"checks": rows, "ok": all(r["state"] == "OK" for r in rows), "source": s["nbc"]["source"]}


@router.post("/applications/{no}/plan")
async def file_plan(no: str, p: PlanIn, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    """The fire plan of every block. Before the fee is paid it also settles the building's size, so one fee covers all the blocks."""
    a, s = await get_app(db, ctx, no, lock=True), await settings_of(db, ctx.tenant_id)
    d = await detail_row(db, a)
    if not describe(a, s, ctx, d)["can"]["plan"]:
        raise conflict("A fire plan is given for a provisional NOC, before it is decided.")
    if len({b.name.strip().lower() for b in p.blocks}) != len(p.blocks):
        raise bad_request("Give each block its own name.")
    total, tallest = round(sum(b.built_up_sqm for b in p.blocks), 2), max(b.height_m for b in p.blocks)
    if a.fee_paid_at is not None or d.permit_app_no:
        if abs(total - a.built_up_sqm) > a.built_up_sqm * 0.05 or abs(tallest - a.height_m) > 0.5:
            said = "The building permission" if d.permit_app_no else "The application the fee was paid for"
            raise bad_request(f"{said} says {a.built_up_sqm:,.0f} sq m and {a.height_m:g} m high; these blocks come to {total:,.0f} sq m and {tallest:g} m.")
    else:
        a.built_up_sqm, a.height_m, a.floors = total, tallest, max(b.floors for b in p.blocks)
        a.risk_score, a.risk_grade, reasons = grade(s, a.occupancy, a.height_m, a.occupants, a.built_up_sqm, bool(a.hazardous_storage))
        a.risk_reasons_json, a.fee = json.dumps(reasons), fee_for(s, a.kind, a.height_m, a.built_up_sqm, a.occupancy)
    plan = p.model_dump(by_alias=True)
    d.plan_json, d.plan_at, d.plan_by = json.dumps(plan), utcnow(), ctx.name
    short = [r for r in plan_rows(s, a.occupancy, plan) if r["state"] != "OK"]
    blocks = f"{len(p.blocks)} block{'' if len(p.blocks) == 1 else 's'}"
    add_event(a, ctx.name, "PLAN_CHECKED", f"Fire plan of {blocks} checked: " + ("everything meets the code" if not short else f"{len(short)} to put right: " + "; ".join(f"{r['en']}{' in ' + r['block'] if r['block'] else ''}" for r in short[:6])
                                                                             + (" and more" if len(short) > 6 else "")))
    await db.commit()
    return describe(a, s, ctx, d)

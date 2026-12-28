"""
Building drawings (SRS BPM-FR-005): a plan sent as DXF on the city's layers is measured and checked against every building rule, with a report of each rule.
What is measured counts, not what was typed. The drawing stays with the application; until one is sent, only the person who tries it out sees it.
"""
import datetime
import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core import dxf, plan_drawing
from app.core.module_kit import bad_request, not_found, utcnow
from app.db.bpm_drawing_models import BpmDrawing
from app.db.session import get_read_db, get_write_db

from .files import MAX_UPLOAD_BYTES, STORAGE_DIR
from .more import loads
from .rules import Ctx, bpm_ctx, get_app, iso, settings_of
from .site import rain_needed

router = APIRouter()
D = BpmDrawing
#: the form's fields a drawing fills, and where each is measured
FIELDS = {"plot_sqm": "plotSqm", "ground_cover_sqm": "groundCoverSqm", "built_up_sqm": "builtUpSqm", "height_m": "heightM", "floors": "floors", "cellars": "cellars", "setback_front_m": "setbackFrontM", "setback_rear_m": "setbackRearM",
          "setback_side_m": "setbackSideM", "parking_slots": "parkingSlots"}


def _measured(data: bytes, unit: Optional[str], layers: List[Dict[str, Any]]) -> Dict[str, Any]:
    try:
        return plan_drawing.measure(dxf.read(data, unit), layers)
    except dxf.DxfError as e:
        raise bad_request(str(e))


async def drawing_for(db: AsyncSession, ctx: Ctx, drawing_id: Optional[str], app_no: Optional[str] = None) -> Optional[BpmDrawing]:
    """The drawing a form names: the person's own and not yet on another application."""
    if not drawing_id:
        return None
    d = await db.scalar(select(D).where(D.tenant_id == ctx.tenant_id, D.id == drawing_id))
    if d is None or d.username != ctx.username or (d.app_no and d.app_no != app_no):
        raise bad_request("The drawing did not arrive. Send it again.")
    return d


def fill(plan: Any, d: Optional[BpmDrawing]) -> None:
    """Puts what was measured in place of what was typed."""
    if d is not None:
        m = loads(d.measured_json, {})
        for name, key in FIELDS.items():
            if hasattr(plan, name):
                setattr(plan, name, m[key])


def drawn_rows(s: Dict[str, Any], d: Optional[BpmDrawing], use: str, ground_water_m3: Optional[float]) -> List[Dict[str, Any]]:
    if d is None:
        return []
    m = loads(d.measured_json, {})
    return plan_drawing.extra_rules(s["drawing"]["rules"], m, use, rain_needed(s, m["builtUpSqm"], ground_water_m3))


def size_doubt(d: Optional[BpmDrawing], plan: Optional[Dict[str, Any]]) -> List[str]:
    """A plot drawn larger or smaller than the surveyed one is a question for the officer."""
    on_map = plan["place"]["areaSqm"] if plan is not None and not plan["place"]["approximate"] else None
    drawn = loads(d.measured_json, {})["plotSqm"] if d is not None else None
    if on_map and drawn and abs(drawn - on_map) > on_map * 0.05:
        return [f"The drawing shows a plot of {drawn:g} sq m, and the city's map has {on_map:g}."]
    return []


def attach(d: Optional[BpmDrawing], app_no: str, checks: List[Dict[str, Any]]) -> None:
    if d is not None:
        d.app_no, d.report_json = app_no, json.dumps(checks)


def drawing_view(d: BpmDrawing, shapes: bool = False) -> Dict[str, Any]:
    m = loads(d.measured_json, {})
    return {"id": d.id, "appNo": d.app_no, "fileName": d.file_name, "addedBy": d.added_by, "addedAt": iso(d.added_at), "measured": m, "report": loads(d.report_json, []), **({"plan": loads(d.shapes_json, {})} if shapes else {})}


async def drawings_of(db: AsyncSession, tenant_id: str, app_no: str) -> List[Dict[str, Any]]:
    """An application's drawings, the latest first."""
    return [drawing_view(d) for d in (await db.execute(select(D).where(D.tenant_id == tenant_id, D.app_no == app_no).order_by(D.added_at.desc()))).scalars().all()]


@router.post("/drawings", status_code=201)
async def send_drawing(file: UploadFile = File(...), unit: Optional[str] = Form(None), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    """Measures a plan. Nothing is applied for yet: the form is filled from it, and it is checked with the rest of the form."""
    s = await settings_of(db, ctx.tenant_id)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise bad_request("The drawing is larger than 5 MB. Keep only the layers the check needs and send it again.")
    if not data:
        raise bad_request("The file is empty.")
    m = await run_in_threadpool(_measured, data, unit, s["drawing"]["layers"])
    folder = STORAGE_DIR / ctx.tenant_id
    # what this person tried out before today and never used
    for old in (await db.execute(select(D).where(D.tenant_id == ctx.tenant_id, D.username == ctx.username, D.app_no.is_(None), D.added_at < utcnow() - datetime.timedelta(days=1)))).scalars().all():
        (folder / old.file_ref).unlink(missing_ok=True)
        await db.delete(old)
    ref = f"{uuid.uuid4().hex}.dxf"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ref).write_bytes(data)
    d = D(tenant_id=ctx.tenant_id, username=ctx.username, added_by=ctx.name, file_ref=ref, file_name=(file.filename or "")[:200] or None, unit=m["unit"], shapes_json=json.dumps({"shapes": m.pop("shapes"), "fronts": m.pop("fronts")}),
          measured_json=json.dumps(m))
    db.add(d)
    await db.commit()
    return drawing_view(d, shapes=True)


@router.get("/drawings/sample")
async def sample_drawing(ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    """A small house on the city's layers, to start a drawing from."""
    text = dxf.write(plan_drawing.sample((await settings_of(db, ctx.tenant_id))["drawing"]["layers"]))
    return Response(text, media_type="application/dxf", headers={"Content-Disposition": 'attachment; filename="sample-plan.dxf"'})


async def _open(db: AsyncSession, ctx: Ctx, drawing_id: str) -> BpmDrawing:
    d = await db.scalar(select(D).options(undefer(D.shapes_json)).where(D.tenant_id == ctx.tenant_id, D.id == drawing_id))
    if d is None or (d.app_no is None and d.username != ctx.username):
        raise not_found("This drawing was not found.")
    if d.app_no is not None:
        await get_app(db, ctx, d.app_no)
    return d


@router.get("/drawings/{drawing_id}")
async def one_drawing(drawing_id: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    return drawing_view(await _open(db, ctx, drawing_id), shapes=True)


@router.get("/drawings/{drawing_id}/file")
async def drawing_file(drawing_id: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    d = await _open(db, ctx, drawing_id)
    path = STORAGE_DIR / ctx.tenant_id / d.file_ref
    if not path.is_file():
        raise not_found("This file was not found.")
    return FileResponse(path, media_type="application/dxf", filename=f"{d.app_no or 'plan'}.dxf")

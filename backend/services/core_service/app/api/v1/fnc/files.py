"""Photos and papers sent to the fire cell, stored outside the database as the other modules do. A file belongs to an application or a building, and only the office and its owner open it."""
import os
import re
import uuid
from pathlib import Path
from typing import Iterable, List, Optional

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, not_found
from app.db.fnc_safety_models import FncFile
from app.db.session import get_read_db, get_write_db

from .rules import Ctx, fnc_ctx, get_app, need_staff

router = APIRouter()
STORAGE_DIR = Path(os.getenv("FNC_STORAGE_DIR", Path(__file__).resolve().parents[4] / "storage" / "fnc"))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
REF_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")
PLACES = "PLACES"  # photos of a fire, before it is known which building it was


async def need_files(db: AsyncSession, tenant_id: str, subjects: Iterable[Optional[str]], refs: Iterable[Optional[str]]) -> List[str]:
    """Only files sent for this very application or building can be put on it."""
    refs, subjects = [r for r in refs if r], [x for x in subjects if x]
    known = set((await db.execute(select(FncFile.ref).where(FncFile.tenant_id == tenant_id, FncFile.subject_no.in_(subjects), FncFile.ref.in_(refs)))).scalars().all()) if refs else set()
    if any(r not in known for r in refs):
        raise bad_request("One of the files did not arrive. Attach it again.")
    return refs


async def _keep(db: AsyncSession, ctx: Ctx, subject: str, file: UploadFile) -> dict:
    ext = ALLOWED_TYPES.get((file.content_type or "").lower())
    if not ext:
        raise bad_request("Only JPG, PNG or WEBP photos and PDF documents can be attached.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise bad_request("The file is larger than 5 MB. Send a smaller photo or scan.")
    if not data:
        raise bad_request("The file is empty.")
    ref, folder = f"{uuid.uuid4().hex}.{ext}", STORAGE_DIR / ctx.tenant_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ref).write_bytes(data)
    db.add(FncFile(ref=ref, tenant_id=ctx.tenant_id, subject_no=subject, name=(file.filename or "")[:200] or None, added_by=ctx.username))
    await db.commit()
    return {"ref": ref, "fileName": file.filename}


@router.post("/applications/{no}/files", status_code=201)
async def upload_to_application(no: str, file: UploadFile = File(...), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    return await _keep(db, ctx, (await get_app(db, ctx, no)).app_no, file)


@router.post("/buildings/{no}/files", status_code=201)
async def upload_to_building(no: str, file: UploadFile = File(...), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    from .register import get_building
    return await _keep(db, ctx, (await get_building(db, ctx, no)).building_no, file)


@router.post("/fires/files", status_code=201)
async def upload_for_fire(file: UploadFile = File(...), ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_write_db)):
    need_staff(ctx)
    return await _keep(db, ctx, PLACES, file)


@router.get("/files/{ref}")
async def open_file(ref: str, ctx: Ctx = Depends(fnc_ctx), db: AsyncSession = Depends(get_read_db)):
    from .register import get_building
    row = await db.scalar(select(FncFile).where(FncFile.tenant_id == ctx.tenant_id, FncFile.ref == ref)) if REF_PATTERN.match(ref) else None
    path = STORAGE_DIR / ctx.tenant_id / ref
    if row is None or not path.is_file():
        raise not_found("This file was not found.")
    if not ctx.staff:
        if row.subject_no == PLACES:
            raise not_found("This file was not found.")
        # an owner opens what belongs to their own application or building, and nobody else's
        if "-FB-" in row.subject_no:
            await get_building(db, ctx, row.subject_no)
        else:
            await get_app(db, ctx, row.subject_no)
    return FileResponse(path, media_type={v: k for k, v in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]])

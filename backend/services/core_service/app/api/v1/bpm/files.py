"""Papers and photos sent with a building application, stored outside the database as the other modules do. Opened only by the office and the applicant."""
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
from app.db.bpm_site_models import BpmRain
from app.db.bpm_work_models import BpmFile
from app.db.session import get_read_db, get_write_db

from .rules import Ctx, bpm_ctx, get_app

router = APIRouter()
STORAGE_DIR = Path(os.getenv("BPM_STORAGE_DIR", Path(__file__).resolve().parents[4] / "storage" / "bpm"))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
REF_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")


async def need_files(db: AsyncSession, tenant_id: str, app_no: str, refs: Iterable[Optional[str]]) -> List[str]:
    """Only files sent for this very application can be put on it."""
    refs = [r for r in refs if r]
    known = set((await db.execute(select(BpmFile.ref).where(BpmFile.tenant_id == tenant_id, BpmFile.app_no == app_no, BpmFile.ref.in_(refs)))).scalars().all()) if refs else set()
    if any(r not in known for r in refs):
        raise bad_request("One of the files did not arrive. Attach it again.")
    return refs


async def keep_file(db: AsyncSession, ctx: Ctx, no: str, file: UploadFile) -> dict:
    """Stores one file for an application, or for a rainwater structure that has none."""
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
    db.add(BpmFile(ref=ref, tenant_id=ctx.tenant_id, app_no=no, name=(file.filename or "")[:200] or None, added_by=ctx.username))
    await db.commit()
    return {"ref": ref, "fileName": file.filename}


@router.post("/applications/{no}/files", status_code=201)
async def upload(no: str, file: UploadFile = File(...), ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_write_db)):
    return await keep_file(db, ctx, (await get_app(db, ctx, no)).app_no, file)


@router.get("/files/{ref}")
async def open_file(ref: str, ctx: Ctx = Depends(bpm_ctx), db: AsyncSession = Depends(get_read_db)):
    row = await db.scalar(select(BpmFile).where(BpmFile.tenant_id == ctx.tenant_id, BpmFile.ref == ref)) if REF_PATTERN.match(ref) else None
    path = STORAGE_DIR / ctx.tenant_id / ref
    if row is None or not path.is_file():
        raise not_found("This file was not found.")
    alone = await db.scalar(select(BpmRain).where(BpmRain.tenant_id == ctx.tenant_id, BpmRain.rain_no == row.app_no))
    if alone is None:
        await get_app(db, ctx, row.app_no)
    elif not (ctx.sees or alone.username == ctx.username):
        raise not_found("This file was not found.")
    return FileResponse(path, media_type={v: k for k, v in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]])

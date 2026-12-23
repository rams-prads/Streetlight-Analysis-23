"""Photos and papers of User Charges, stored outside the database as the other modules do."""
import os
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request, not_found
from app.db.session import get_read_db
from app.db.uch_models import UchFine, UchPaper, UchPickup
from app.db.uch_place_models import UchBooking, UchParkAction, UchParkPass, UchRoadEvent
from .common import UchContext, uch_context

router = APIRouter()

STORAGE_DIR = Path(os.getenv("UCH_STORAGE_DIR", Path(__file__).resolve().parents[4] / "storage" / "uch"))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
REF_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")


def upload_exists(tenant_id: str, ref: Optional[str]) -> bool:
    return bool(REF_PATTERN.match(ref or "")) and (STORAGE_DIR / tenant_id / ref).is_file()


def need_photo(tenant_id: str, ref: Optional[str], message: str = "Add a photo.") -> str:
    if not upload_exists(tenant_id, ref):
        raise bad_request(message)
    return ref


@router.post("/uploads", status_code=201)
async def upload(file: UploadFile = File(...), ctx: UchContext = Depends(uch_context)):
    ctx.require("users.view", "portal.use", "parking.view", "parking.contract")
    ext = ALLOWED_TYPES.get((file.content_type or "").lower())
    if not ext:
        raise bad_request("Only JPG, PNG or WEBP photos and PDF documents can be attached.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise bad_request("The file is larger than 5 MB. Send a smaller photo or scan.")
    if not data:
        raise bad_request("The file is empty.")
    ref = f"{uuid.uuid4().hex}.{ext}"
    folder = STORAGE_DIR / ctx.tenant_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ref).write_bytes(data)
    return {"ref": ref, "sizeBytes": len(data), "contentType": file.content_type, "fileName": file.filename}


@router.get("/files/{ref}")
async def open_file(ref: str, ctx: UchContext = Depends(uch_context), db: AsyncSession = Depends(get_read_db)):
    """Staff open any file of the module; a citizen only a file of something that is theirs."""
    if not upload_exists(ctx.tenant_id, ref):
        raise not_found("This file was not found.")
    if ctx.is_citizen:
        mine = await db.scalar(select(UchPaper.id).where(UchPaper.tenant_id == ctx.tenant_id, UchPaper.file_ref == ref, or_(
            UchPaper.added_by == ctx.username,
            UchPaper.ref_no.in_(select(UchBooking.booking_no).where(UchBooking.tenant_id == ctx.tenant_id, UchBooking.username == ctx.username)),
            UchPaper.ref_no.in_(select(UchRoadEvent.event_no).where(UchRoadEvent.tenant_id == ctx.tenant_id, UchRoadEvent.username == ctx.username)),
            UchPaper.ref_no.in_(select(UchParkPass.pass_no).where(UchParkPass.tenant_id == ctx.tenant_id, UchParkPass.username == ctx.username)))))
        mine = mine or await db.scalar(select(UchPickup.id).where(UchPickup.tenant_id == ctx.tenant_id, UchPickup.photo_ref == ref, UchPickup.username == ctx.username))
        if not mine:
            raise not_found("This file was not found.")
    elif not ctx.can("users.view"):  # parking staff see parking photos only
        ctx.require("parking.view")
        if not await db.scalar(select(UchParkAction.id).where(UchParkAction.tenant_id == ctx.tenant_id, UchParkAction.photo_ref == ref)):
            raise not_found("This file was not found.")
    elif ctx.ward_ids is not None:
        ward = await db.scalar(select(UchFine.ward_id).where(UchFine.tenant_id == ctx.tenant_id, UchFine.photo_ref == ref))
        if ward:
            ctx.ensure_scope(ward)
    return FileResponse(STORAGE_DIR / ctx.tenant_id / ref, media_type={v: k for k, v in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]])


def keep_papers(db: AsyncSession, ctx: UchContext, ref_type: str, ref_no: str, refs, kind: str, title: str) -> None:
    """Files papers against a record (UCH-FR-020). A file that was never uploaded is refused."""
    for i, ref in enumerate(refs or [], start=1):
        if not upload_exists(ctx.tenant_id, ref):
            raise bad_request("One of the files did not arrive. Attach it again.")
        db.add(UchPaper(tenant_id=ctx.tenant_id, ref_type=ref_type, ref_no=ref_no, kind=kind, title=title if len(refs) == 1 else f"{title} {i}", file_ref=ref, added_by=ctx.username))


async def papers_of(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str):
    rows = (await db.execute(select(UchPaper).where(UchPaper.tenant_id == tenant_id, UchPaper.ref_type == ref_type, UchPaper.ref_no == ref_no).order_by(UchPaper.added_at))).scalars().all()
    return [{"ref": p.file_ref, "title": p.title, "kind": p.kind, "at": p.added_at} for p in rows]

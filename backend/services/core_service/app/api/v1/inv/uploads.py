"""Quotations, minutes, delivery papers and photos, stored outside the database as the other modules do."""
import os
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse

from app.core.module_kit import bad_request, not_found

from .common import InvContext, inv_context

router = APIRouter()
STORAGE_DIR = Path(os.getenv("INV_STORAGE_DIR", Path(__file__).resolve().parents[4] / "storage" / "inv"))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
REF_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")


def upload_exists(tenant_id: str, ref: Optional[str]) -> bool:
    return bool(REF_PATTERN.match(ref or "")) and (STORAGE_DIR / tenant_id / ref).is_file()


def need_file(tenant_id: str, ref: Optional[str], message: str = "The file did not arrive. Attach it again.") -> str:
    if not upload_exists(tenant_id, ref):
        raise bad_request(message)
    return ref


@router.post("/uploads", status_code=201)
async def upload(file: UploadFile = File(...), ctx: InvContext = Depends(inv_context)):
    ctx.require("request.ask", "buy.view", "goods.inspect")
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
    return {"ref": ref, "sizeBytes": len(data), "contentType": file.content_type, "fileName": file.filename}


@router.get("/files/{ref}")
async def open_file(ref: str, ctx: InvContext = Depends(inv_context)):
    """Papers of the stores are for the office that works on them."""
    ctx.require("stock.view", "buy.view")
    if not upload_exists(ctx.tenant_id, ref):
        raise not_found("This file was not found.")
    return FileResponse(STORAGE_DIR / ctx.tenant_id / ref, media_type={v: k for k, v in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]])

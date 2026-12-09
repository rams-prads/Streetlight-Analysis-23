"""
Documents a trader attaches to an application (the rent agreement, the owner's consent, copies of registrations), stored
outside the database as Property Tax does, and opened only through the application they belong to.
"""
import os
import re
import uuid
from pathlib import Path
from typing import Tuple

from fastapi import UploadFile

from app.core.module_kit import bad_request, loads, not_found
from app.db.trl_models import TrlApplication

STORAGE_DIR = Path(os.getenv("TRL_STORAGE_DIR", Path(__file__).resolve().parents[4] / "storage" / "trl"))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
REF_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf)$")


async def store_upload(tenant_id: str, file: UploadFile) -> dict:
    ext = ALLOWED_TYPES.get((file.content_type or "").lower())
    if not ext:
        raise bad_request("Only JPG, PNG or WEBP photos and PDF documents can be attached.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise bad_request("The file is larger than 5 MB. Send a smaller photo or scan.")
    if not data:
        raise bad_request("The file is empty.")
    ref = f"{uuid.uuid4().hex}.{ext}"
    folder = STORAGE_DIR / tenant_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ref).write_bytes(data)
    return {"ref": ref, "sizeBytes": len(data), "contentType": file.content_type, "fileName": file.filename}


def upload_exists(tenant_id: str, ref: str) -> bool:
    return bool(REF_PATTERN.match(ref or "")) and (STORAGE_DIR / tenant_id / ref).is_file()


def document_path(app: TrlApplication, ref: str) -> Tuple[Path, str]:
    """The file of one of this application's documents; nothing else can be opened this way."""
    if not REF_PATTERN.match(ref or "") or ref not in {d.get("ref") for d in loads(app.documents_json, [])}:
        raise not_found("This application has no such document.")
    path = STORAGE_DIR / app.tenant_id / ref
    if not path.is_file():
        raise not_found("The document's file is missing.")
    return path, {v: k for k, v in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]]

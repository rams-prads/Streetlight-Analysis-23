"""Photos and papers of Town Planning, stored outside the database as the other modules do."""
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
from app.db.tpl_land_models import TplGoods, TplTaking
from app.db.tpl_models import TplCase, TplNotice, TplObjection, TplPaper, TplPlan, TplVisit
from .common import TplContext, tpl_context

router = APIRouter()

STORAGE_DIR = Path(os.getenv("TPL_STORAGE_DIR", Path(__file__).resolve().parents[4] / "storage" / "tpl"))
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
async def upload(file: UploadFile = File(...), ctx: TplContext = Depends(tpl_context)):
    ctx.require("check.use")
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


def send_file(tenant_id: str, ref: str) -> FileResponse:
    return FileResponse(STORAGE_DIR / tenant_id / ref, media_type={v: k for k, v in ALLOWED_TYPES.items()}[ref.rsplit(".", 1)[1]])


@router.get("/files/{ref}")
async def open_file(ref: str, ctx: TplContext = Depends(tpl_context), db: AsyncSession = Depends(get_read_db)):
    """The office opens any file here; a citizen a public one, one they sent, or one of an application, notice or plot that is theirs."""
    if not upload_exists(ctx.tenant_id, ref):
        raise not_found("This file was not found.")
    if not ctx.can("cases.view"):
        ctx.require("portal.use")
        t, mine = ctx.tenant_id, select(TplCase.case_no).where(TplCase.tenant_id == ctx.tenant_id, TplCase.username == ctx.username)
        lands = select(TplTaking.taking_no).where(TplTaking.tenant_id == t, TplTaking.username == ctx.username)
        looks = [select(TplPaper.id).where(TplPaper.tenant_id == t, TplPaper.file_ref == ref, or_(TplPaper.is_public.is_(True), TplPaper.added_by == ctx.username, TplPaper.ref_no.in_(mine), TplPaper.ref_no.in_(lands))),
                 select(TplVisit.id).where(TplVisit.tenant_id == t, TplVisit.ref_no.in_(mine), TplVisit.photos_json.contains(ref)),
                 select(TplNotice.id).where(TplNotice.tenant_id == t, TplNotice.ref_no.in_(mine), or_(TplNotice.served_photo == ref, TplNotice.answer_file == ref)),
                 select(TplGoods.id).where(TplGoods.tenant_id == t, TplGoods.case_no.in_(mine), TplGoods.photo_ref == ref),
                 select(TplObjection.id).where(TplObjection.tenant_id == t, TplObjection.username == ctx.username, TplObjection.file_ref == ref)]
        for look in looks:
            if await db.scalar(look.limit(1)):
                break
        else:
            raise not_found("This file was not found.")
    return send_file(ctx.tenant_id, ref)


async def public_file(db: AsyncSession, tenant_id: str, ref: str) -> FileResponse:
    """A plan document, for anyone: only while its plan is on the public page."""
    ok = upload_exists(tenant_id, ref) and await db.scalar(select(TplPaper.id).join(TplPlan, TplPlan.plan_no == TplPaper.ref_no).where(
        TplPaper.tenant_id == tenant_id, TplPlan.tenant_id == tenant_id, TplPaper.file_ref == ref, TplPaper.is_public.is_(True), TplPlan.state.in_(("OBJECTIONS", "APPROVED", "IN_FORCE", "REPLACED"))).limit(1))
    if not ok:
        raise not_found("This file was not found.")
    return send_file(tenant_id, ref)


def keep_papers(db: AsyncSession, ctx: TplContext, ref_type: str, ref_no: str, refs, kind: str, title: str, public: bool = False) -> None:
    """Files papers against a record. A file that was never uploaded is refused."""
    refs = list(refs or [])
    for i, ref in enumerate(refs, start=1):
        need_file(ctx.tenant_id, ref, "One of the files did not arrive. Attach it again.")
        db.add(TplPaper(tenant_id=ctx.tenant_id, ref_type=ref_type, ref_no=ref_no, kind=kind, title=title if len(refs) == 1 else f"{title} {i}", file_ref=ref, is_public=public, added_by=ctx.username))


async def papers_of(db: AsyncSession, tenant_id: str, ref_type: str, ref_no: str, public_only: bool = False):
    stmt = select(TplPaper).where(TplPaper.tenant_id == tenant_id, TplPaper.ref_type == ref_type, TplPaper.ref_no == ref_no)
    if public_only:
        stmt = stmt.where(TplPaper.is_public.is_(True))
    rows = (await db.execute(stmt.order_by(TplPaper.added_at))).scalars().all()
    return [{"ref": p.file_ref, "title": p.title, "kind": p.kind, "at": p.added_at} for p in rows]

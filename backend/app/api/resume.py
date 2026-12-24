import io
import unicodedata
import zipfile
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import CurrentUser, Db
from app.models import Resume
from app.schemas.api import ResumeOut

router = APIRouter(prefix="/auth/me/resume", tags=["Resume"])

MAX_BYTES = 5 * 1024 * 1024
MEDIA_TYPES = {"pdf": "application/pdf", "doc": "application/msword", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def kind_of(content: bytes) -> str | None:
    """What the file really is. Its name and the type the browser reports can both be wrong."""
    if b"%PDF-" in content[:1024]:
        return "pdf"
    if content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and "WordDocument".encode("utf-16-le") in content:
        return "doc"
    if content.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:  # only the list of files is read; nothing is unpacked
                return "docx" if "word/document.xml" in archive.namelist() else None
        except (zipfile.BadZipFile, ValueError, NotImplementedError):
            return None
    return None


def clean_name(filename: str, kind: str) -> str:
    """A plain file name that ends in what the file really is."""
    name = filename.replace("\\", "/").rpartition("/")[2]
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    stem, dot, ending = name.rpartition(".")
    if not dot or ending.lower() not in MEDIA_TYPES:
        stem = name
    return f"{stem.strip(' .')[:150] or 'resume'}.{kind}"


@router.get("")
async def read_resume(user: CurrentUser, db: Db) -> ResumeOut | None:
    """The uploaded resume, without its content. null if there is none."""
    return await db.get(Resume, user.id)


@router.put("", openapi_extra={"requestBody": {"required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
async def upload_resume(request: Request, user: CurrentUser, db: Db, filename: Annotated[str, Query(min_length=1, max_length=300)]) -> ResumeOut:
    """Stores the request body as the user's resume, in place of an earlier one."""
    content = bytearray()
    async for chunk in request.stream():
        content += chunk
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "This file is larger than 5 MB. Please choose a smaller one.")
    if not content:
        raise HTTPException(422, "This file is empty.")
    kind = kind_of(bytes(content))
    if kind is None:
        raise HTTPException(422, "Please choose a PDF or Word file (.pdf, .doc or .docx).")
    values = {"filename": clean_name(filename, kind), "size": len(content), "content": bytes(content), "uploaded_at": func.now()}
    statement = insert(Resume).values(user_id=user.id, **values).on_conflict_do_update(index_elements=["user_id"], set_=values)
    row = (await db.execute(statement.returning(Resume.filename, Resume.size, Resume.uploaded_at))).one()
    return ResumeOut.model_validate(row)


@router.get("/file", response_class=Response)
async def download_resume(user: CurrentUser, db: Db) -> Response:
    row = (await db.execute(select(Resume.filename, Resume.content).where(Resume.user_id == user.id))).one_or_none()
    if row is None:
        raise HTTPException(404, "You have not uploaded a resume.")
    # Always a download: a file from outside must never be opened as a page of this site.
    return Response(row.content, media_type=MEDIA_TYPES[row.filename.rpartition(".")[2]],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(row.filename, safe='')}", "Cache-Control": "private, no-store"})


@router.delete("", status_code=204)
async def delete_resume(user: CurrentUser, db: Db) -> None:
    await db.execute(delete(Resume).where(Resume.user_id == user.id))

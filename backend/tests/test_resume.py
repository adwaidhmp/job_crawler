"""Uploading, downloading and deleting the user's own resume."""
import io
import zipfile

import pytest
from psycopg.errors import UndefinedTable
from sqlalchemy.exc import ProgrammingError

from app.api.resume import MAX_BYTES
from tests.conftest import sign_up

URL = "/auth/me/resume"
PDF = b"%PDF-1.7\n" + b"x" * 200
DOC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600 + "WordDocument".encode("utf-16-le")


def zipped(name):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, "x")
    return buffer.getvalue()


async def upload(api, content, filename="My CV.pdf", **options):
    return await api.put(URL, content=content, params={"filename": filename}, **options)


async def test_resume_is_uploaded_replaced_downloaded_and_deleted(api):
    assert (await api.get(URL)).json() is None and (await api.get(f"{URL}/file")).status_code == 404
    first = await upload(api, PDF, "Résumé 2026.pdf")
    assert first.status_code == 200 and (first.json()["filename"], first.json()["size"]) == ("Résumé 2026.pdf", len(PDF))
    file = await api.get(f"{URL}/file")
    assert file.content == PDF and file.headers["content-type"] == "application/pdf"
    assert file.headers["content-disposition"] == "attachment; filename*=UTF-8''R%C3%A9sum%C3%A9%202026.pdf" and file.headers["x-content-type-options"] == "nosniff"
    docx = zipped("word/document.xml")
    second = await upload(api, docx, "new.docx")
    assert (await api.get(URL)).json() == second.json() and second.json()["filename"] == "new.docx"
    assert (await api.get(f"{URL}/file")).content == docx
    assert (await api.delete(URL)).status_code == 204 and (await api.get(URL)).json() is None


async def test_resume_belongs_to_one_user(api, anon):
    await upload(api, PDF)
    other = await sign_up(anon, "other@example.com")
    assert (await anon.get(URL, headers=other)).json() is None and (await anon.get(f"{URL}/file", headers=other)).status_code == 404
    await anon.delete(URL, headers=other)
    await upload(anon, DOC, "theirs.doc", headers=other)
    assert (await api.get(f"{URL}/file")).content == PDF
    del anon.headers["Authorization"]
    assert [(await anon.request(m, u, params={"filename": "x.pdf"})).status_code for m, u in (("GET", URL), ("PUT", URL), ("DELETE", URL), ("GET", f"{URL}/file"))] == [401] * 4


@pytest.mark.parametrize(("content", "status"), [
    (b"", 422), (b"<script>alert(1)</script>", 422), (b"MZ\x90", 422), (zipped("xl/workbook.xml"), 422), (b"PK\x03\x04broken", 422), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 a spreadsheet", 422),
    (PDF + b"x" * MAX_BYTES, 413)])
async def test_other_files_are_refused_and_the_old_resume_stays(api, content, status):
    await upload(api, PDF)
    refused = await upload(api, content, "cv.pdf")
    assert refused.status_code == status and refused.json()["detail"]
    assert (await api.get(f"{URL}/file")).content == PDF


@pytest.mark.parametrize(("filename", "stored"), [
    ("cv.exe", "cv.exe.pdf"), ("../../etc/passwd", "passwd.pdf"), ("C:\\Users\\me\\cv.PDF", "cv.pdf"), ("a\r\nSet-Cookie: x.pdf", "aSet-Cookie: x.pdf"),
    ("cv\u202efdp.exe", "cvfdp.exe.pdf"), ("cv.docx", "cv.pdf"), ("...", "resume.pdf"), ("x" * 299, "x" * 150 + ".pdf")])
async def test_file_names_are_cleaned(api, filename, stored):
    assert (await upload(api, PDF, filename)).json()["filename"] == stored
    assert (await api.get(f"{URL}/file")).status_code == 200


async def test_largest_allowed_file(api):
    assert (await upload(api, PDF.ljust(MAX_BYTES, b"x"))).json()["size"] == MAX_BYTES


async def test_an_app_that_was_updated_but_not_restarted_says_so(api, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models import Resume
    real = AsyncSession.get

    async def get(self, model, *args, **kwargs):
        if model is Resume:
            raise ProgrammingError("", {}, UndefinedTable())
        return await real(self, model, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "get", get)
    answer = await api.get(URL)
    assert answer.status_code == 503 and "restart" in answer.json()["detail"]

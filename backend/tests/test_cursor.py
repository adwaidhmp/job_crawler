"""Lists are continued with a cursor. Whatever the sorting, following the cursors gives every item once, in order."""
import base64
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.db import session_scope
from app.models import Job, JobApplication, JobMatchResult, JobSearchProfile, Notification, User
from tests.conftest import sign_up
from tests.factories import criteria

SORTS = ("match", "newest", "experience", "salary", "company")
START = datetime(2026, 12, 1, 10, 0, 0, 123456, tzinfo=UTC)


async def add_jobs(count: int, first: int = 0) -> None:
    """Jobs with many ties and many empty values, which is where paging goes wrong."""
    async with session_scope() as db:
        profile = (await db.execute(select(JobSearchProfile))).scalar_one_or_none()
        if profile is None:
            user = (await db.execute(select(User).where(User.email == "me@example.com"))).scalar_one()
            profile = JobSearchProfile(user_id=user.id, name="Mine", **criteria().profile_columns())
            db.add(profile)
            await db.flush()
        for n in range(first, first + count):
            job = Job(title=f"Job {n}", title_norm=f"job {n}", company=["acme", "Acme", "Émile & Söhne", "zeta"][n % 4], company_norm=f"c{n}", apply_url="https://x.example", content_hash=str(n),
                      countries=[], status="active", posted_at=None if n % 3 == 0 else START + timedelta(microseconds=n // 4), experience_min=None if n % 5 == 0 else n % 3 + 0.1,
                      salary_usd_annual=None if n % 2 else 1000 / (n % 6 + 3))
            db.add(job)
            await db.flush()
            db.add(JobMatchResult(profile_id=profile.id, job_id=job.id, input_hash="x", score=60 + n % 3, method="rules", breakdown=[], explanation="", recommended_action=""))


async def follow(api, path: str, limit: int, **params) -> list[int]:
    ids, cursor = [], None
    while True:
        response = await api.get(path, params=params | {"limit": limit} | ({"cursor": cursor} if cursor else {}))
        assert response.status_code == 200, response.text
        part = response.json()
        assert 0 < len(part["items"]) <= limit
        ids += [i["id"] for i in part["items"]]
        cursor = part["next_cursor"]
        if cursor is None:
            assert len(ids) == part["total"]
            return ids


@pytest.mark.parametrize("sort", SORTS)
async def test_every_job_comes_once_and_in_order(api, sort):
    await add_jobs(24)
    whole = await follow(api, "/jobs", 100, sort=sort)
    assert len(set(whole)) == 24
    for limit in (1, 5, 8, 23, 24):  # 8 and 24 end exactly on the last item
        assert await follow(api, "/jobs", limit, sort=sort) == whole, limit
    assert len(await follow(api, "/jobs", 5, sort=sort, min_score=61)) == 16


async def test_new_and_removed_jobs_do_not_shift_the_list(api):
    await add_jobs(12)
    whole = await follow(api, "/jobs", 100)
    first = (await api.get("/jobs", params={"limit": 5})).json()
    await add_jobs(6, first=12)
    async with session_scope() as db:
        await db.execute(update(JobMatchResult).where(JobMatchResult.job_id > 12).values(score=99))  # new jobs, above everything already shown
        await db.execute(update(Job).where(Job.id == whole[4]).values(status="expired"))  # the item that the cursor points at
    following = (await api.get("/jobs", params={"limit": 7, "cursor": first["next_cursor"]})).json()
    assert [j["id"] for j in following["items"]] == whole[5:] and following["next_cursor"] is None


async def test_applications_and_notifications(api):
    await add_jobs(9)
    async with session_scope() as db:
        user = (await db.execute(select(User))).scalar_one()
        for n in range(1, 10):
            db.add(JobApplication(user_id=user.id, job_id=n, status="applied" if n % 2 else "offer", updated_at=START + timedelta(days=n // 3)))
            db.add(Notification(user_id=user.id, type="new_match", title=str(n), dedupe_key=str(n), created_at=START + timedelta(days=n // 3)))
    for path in ("/applications", "/notifications"):
        assert await follow(api, path, 2) == await follow(api, path, 100) == list(range(9, 0, -1)), path
    assert len(await follow(api, "/applications", 2, status="applied")) == 5
    other = await sign_up(api, "other@example.com")
    cursor = (await api.get("/applications", params={"limit": 2})).json()["next_cursor"]
    for path in ("/applications", "/jobs"):  # a cursor gives no access
        assert (await api.get(path, params={"cursor": cursor if path == "/applications" else None}, headers=other)).json()["items"] == []


async def test_damaged_cursors_are_refused(api):
    await add_jobs(3)
    good = (await api.get("/jobs", params={"limit": 1})).json()["next_cursor"]

    def made(*data) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode()

    when = START.isoformat()
    for bad in ("x", "é", "!!!!", made(), made("match"), made("match", 60, when), made("match", "60", when, 1), made("match", 60, "soon", 1), made("match", 60, 5, 1), made("match", None, when, 1),
                made("match", 60, when, 2**40), made("match", True, when, 1), made("match", 60, "2026-12-01T10:00:00", 1), made("newest", when, 1), made("company", "a\x00", 60, 1), good[:-6]):
        response = await api.get("/jobs", params={"cursor": bad, "sort": "company" if bad.startswith(made("company")[:12]) else "match"})
        assert response.status_code == 422, bad
    assert (await api.get("/jobs", params={"cursor": good, "sort": "salary"})).status_code == 422
    assert (await api.get("/jobs", params={"limit": 101})).status_code == 422

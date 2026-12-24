from sqlalchemy import func, select

from app.models import Job, JobSourceLink
from app.services.deduplication.service import ingest, lock_companies
from tests.factories import LONG, listing

OTHER = "<p>" + "You will own the warehouse robots, their sensors and the floor safety programme across three sites. " * 8 + "</p>"


async def counts(db):
    return ((await db.execute(select(func.count()).select_from(Job))).scalar_one(), (await db.execute(select(func.count()).select_from(JobSourceLink))).scalar_one())


async def add(db, **overrides):
    return await ingest(db, listing(**overrides), {"raw": True})


async def seed(db):
    from app.services.discovery.engine import sync_sources
    await sync_sources(db)


async def test_same_listing_again_is_an_update(db):
    await seed(db)
    first, second = await add(db), await add(db)
    assert first.is_new and not second.is_new and not second.changed
    changed = await add(db, description_html=LONG + "<p>Now also Kafka.</p>")
    assert changed.changed and changed.job.id == first.job.id
    assert await counts(db) == (1, 1)


async def test_same_vacancy_on_another_site_is_grouped(db):
    await seed(db)
    first = await add(db)
    second = await add(db, source_key="lever", external_id="x:9", url="https://jobs.lever.co/acme/9", company="ACME, Inc.", title="Back-End Developer", location="Bengaluru")
    assert second.job.id == first.job.id
    assert await counts(db) == (1, 2)


async def test_same_apply_url_is_grouped_even_with_different_text(db):
    await seed(db)
    url = "https://acme.com/careers/backend-developer-448812"
    first = await add(db, apply_url=url)
    second = await add(db, source_key="arbeitnow", external_id="b", url="https://www.arbeitnow.com/jobs/b", apply_url=url + "?utm_source=an", company="Acme Payments", description_html="<p>Short.</p>")
    assert second.job.id == first.job.id


async def test_similar_titles_are_not_enough(db):
    await seed(db)
    first = await add(db)
    different = [
        dict(description_html=OTHER), dict(title="Senior Backend Developer"), dict(location="Mumbai, India"), dict(company="Another Ltd"),
        dict(title="Backend Developer II"), dict(description_html="<p>Short excerpt.</p>", location=None),
    ]
    for number, change in enumerate(different):
        result = await add(db, source_key="lever", external_id=f"n{number}", url=f"https://jobs.lever.co/n/{number}", **change)
        assert result.is_new and result.job.id != first.job.id, change


async def test_generic_careers_url_does_not_merge(db):
    await seed(db)
    await add(db, apply_url="https://acme.com/careers")
    other = await add(db, source_key="lever", external_id="2", url="https://jobs.lever.co/acme/2", apply_url="https://acme.com/careers", description_html=OTHER)
    assert other.is_new


async def test_expired_job_returns_when_listed_again_and_salary_is_filled_in(db):
    await seed(db)
    first = await add(db)
    first.job.status, first.job.expired_reason = "expired", "gone"
    await db.flush()
    await add(db)
    assert first.job.status == "active" and first.job.expired_reason is None
    await add(db, source_key="lever", external_id="3", url="https://jobs.lever.co/acme/3", salary_min=10, salary_max=20, currency="USD", period="hour")
    assert first.job.salary_max == 20 and first.job.salary_usd_annual == 41600


async def test_company_locks(db):
    await lock_companies(db, ["B", "A", "a inc"])

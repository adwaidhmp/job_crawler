"""Finding published HR contacts. No test reaches the internet."""
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from psycopg.errors import UndefinedTable
from sqlalchemy import select, update
from sqlalchemy.exc import ProgrammingError

from app.core.db import session_scope
from app.models import CompanyContacts
from app.services.contacts import service, website
from app.services.contacts.extract import from_page, from_text, region_of
from app.services.contacts.service import claim, find_contacts
from app.services.contacts.website import resembles
from app.services.crawling import safety
from app.services.crawling.browser import BrowserUnavailable
from app.services.crawling.fetcher import Fetcher
from app.services.discovery.engine import run_session
from tests.factories import LONG, criteria
from tests.fakes import source, use_sources

SITE = "https://acme.com"
SHARED = "warehouse robotics forklift conveyor palletising logistics barcode picking inventory automation"
OTHERS = [f"python developer building common software products number {n}" for n in range(200)]


def brief(contacts):
    return [(c.kind, c.value, c.hr) for c in contacts]


def test_contacts_in_a_job_posting():
    text = """Send your resume to priya.nair [at] acme [dot] com or call HR on 98470 12345.
        Questions? info@acme.com. Order 9847012399 is unrelated.
        Privacy: privacy@acme.com. Disability: candidate-accommodations@acme.com, noreply@acme.com, you@example.com, logo@2x.png"""
    assert brief(from_text(text, region="IN")) == [("email", "priya.nair@acme.com", True), ("phone", "+91 98470 12345", True), ("email", "info@acme.com", False)]
    assert from_text("Call us: 98470 12345") == []  # without a country, a local number could be anything
    assert brief(from_text("Call us: +91 98470 12345")) == [("phone", "+91 98470 12345", False)]
    assert (region_of("https://acme.in"), region_of("https://acme.io"), region_of(None, ["India"]), region_of(None, ["India", "Germany"])) == ("IN", None, "IN", None)


def test_contacts_on_a_company_page():
    hidden = (bytes([7]) + bytes(b ^ 7 for b in b"info@acme.com")).hex()
    page = """<script type="application/ld+json">{"@type": "Organization", "contactPoint": [{"@type": "ContactPoint", "contactType": "recruitment", "telephone": "+91 484 400 1234"}]}</script>
        <p>Careers <a href="mailto:Careers@acme.com?subject=Hi">Write to us</a></p><p>Designed by <a href="mailto:hello@agency.example.net">Agency</a></p>
        <p>Our CEO: <a href="mailto:sam.lee@acme.com">Sam Lee</a></p><p>Fax: +91 484 400 9999</p><p>Reception <a href="tel:+914844005678">call</a></p>
        <p><span>Email</span><a href="/x">office@acme.com</a><span>Phone</span></p>
        <p><span data-cfemail="HIDDEN">[email protected]</span></p>""".replace("HIDDEN", hidden)
    assert set(brief(from_page(page, f"{SITE}/contact", "IN"))) == {
        ("email", "careers@acme.com", True), ("phone", "+91 484 400 1234", True), ("email", "info@acme.com", False), ("email", "office@acme.com", False),
        ("phone", "+91 484 400 5678", False)}  # not the CEO, the agency or the fax


def test_addresses_that_belong_to_a_company():
    for company, url in (("Acme Software Pvt Ltd", "https://www.acme.com"), ("Hevo Data", "https://hevodata.com/x"), ("HackerRank Careers", "https://hackerrank.com")):
        assert resembles(company, url), company
    for company, url in (("Acme", "https://gmail.com"), ("Hevo Data", "https://data.com"), ("Rise Labs", "https://sunrise.com")):
        assert not resembles(company, url), company


@pytest.fixture
def web(infra, monkeypatch):
    async def no_wait(*_):
        pass

    async def resolve(host, port):
        if host not in ("acme.com", "www.acme.com", "hypeon.ai"):
            raise OSError("unknown host")
        return ["93.184.216.34"]

    class NoBrowser:
        def __init__(self, *_):
            pass

        async def __aenter__(self):
            raise BrowserUnavailable

        async def __aexit__(self, *_):
            pass

    monkeypatch.setattr(Fetcher, "_wait_turn", no_wait)
    monkeypatch.setattr(service, "Browser", NoBrowser)
    monkeypatch.setattr(safety, "resolve_public", resolve)
    with respx.mock(assert_all_called=False) as router:
        router.get(path="/robots.txt").respond(404)
        yield router


async def searched(api, queued, monkeypatch, settings, **item):
    """One finished search with one job. Returns the companies to look up."""
    use_sources(monkeypatch, source("good", [{"company": "Acme Software"} | item]))
    assert (await api.post("/search/start", json={"criteria": criteria().model_dump()})).status_code == 202
    return await run_session(queued[-1], settings)


async def look_up(companies, settings):
    async with httpx.AsyncClient(follow_redirects=True) as client:
        await find_contacts(companies, settings, fetcher=Fetcher(settings, client))


async def test_a_search_looks_up_the_companies_of_relevant_jobs(api, queued, monkeypatch, settings, web):
    companies = await searched(api, queued, monkeypatch, settings, description_html=LONG + "<p>Apply to jobs@acme.com</p>")
    assert companies == ["acme software"]
    job = (await api.get("/jobs")).json()["items"][0]
    assert job["contacts"]["status"] == "searching" and [c["value"] for c in job["contacts"]["items"]] == ["jobs@acme.com"]  # the posting's own is there at once
    web.get(f"{SITE}/").respond(html="<title>Acme</title><a href='/contact'>Contact</a><a href='/careers'>Careers</a><a href='/blog/hiring'>Blog</a><a href='/pricing'>Pricing</a>")
    contact = web.get(f"{SITE}/contact").respond(html="<p>Phone: <a href='tel:+914844005678'>+91 484 400 5678</a></p>")
    web.get(f"{SITE}/careers").respond(html="<p>Send your CV to hr@acme.com</p>")
    blog = web.get(f"{SITE}/blog/hiring").respond(html="x")
    await look_up(companies, settings)
    found = (await api.get(f"/jobs/{job['id']}")).json()["contacts"]
    assert found["status"] == "done" and found["website"] == f"{SITE}/" and not found["website_guessed"]  # known from the address in the posting
    assert [(c["value"], c["hr"], c["page"]) for c in found["items"]] == [
        ("jobs@acme.com", True, None), ("hr@acme.com", True, f"{SITE}/careers"), ("+91 484 400 5678", False, f"{SITE}/contact")]
    assert contact.called and not blog.called
    assert await searched(api, queued, monkeypatch, settings) == []  # the answer is remembered


async def test_website_is_guessed_from_the_name_only_if_the_page_names_the_company(api, queued, monkeypatch, settings, web):
    companies = await searched(api, queued, monkeypatch, settings)
    web.get(f"{SITE}/").respond(html="<title>Acme Anvils</title>Buy this domain")
    await look_up(companies, settings)
    job = (await api.get("/jobs")).json()["items"][0]
    assert job["contacts"] == {"status": "done", "website": None, "website_guessed": False, "checked_at": job["contacts"]["checked_at"], "items": []}
    async with session_scope() as db:
        await db.execute(update(CompanyContacts).values(checked_at=datetime.now(UTC) - timedelta(hours=2)))
    monkeypatch.setattr(service, "Likeness", lambda company, postings, _: website.Likeness(company, [f"{SHARED} {p}" for p in postings], OTHERS))
    web.get(f"{SITE}/").respond(html=f"<title>Acme Software</title><p>{SHARED}</p><footer>info@acme.com</footer>")
    web.get(url__startswith=f"{SITE}/").respond(404)
    from app.core.redis import get_redis
    await get_redis().flushdb()  # forget the cached page

    calls = []

    async def enqueue(names):
        calls.append(names)

    from app.api import jobs
    monkeypatch.setattr(jobs, "enqueue_contacts", enqueue)
    first, second = [await api.post(f"/jobs/{job['id']}/contacts") for _ in range(2)]
    assert first.status_code == 202 and first.json()["status"] == second.json()["status"] == "searching" and calls == [companies]  # asked twice, looked up once
    await look_up(companies, settings)
    found = (await api.get(f"/jobs/{job['id']}")).json()["contacts"]
    assert found["website_guessed"] and [c["value"] for c in found["items"]] == ["info@acme.com"]


def test_a_site_must_be_about_the_same_business_as_the_postings():
    acme = website.Likeness("Acme", [f"Developer building software. {SHARED}"], OTHERS)
    assert acme.score(f"Acme. We sell {SHARED}") > 40
    assert acme.score("Acme credit cards. Common software products, building, developer, inventory") == 0  # another Acme
    assert website.Likeness("Quantum Strides LLC", [SHARED], OTHERS).score("Quantum Strides: robotics, forklift, barcode") > 0  # few companies share such a name
    assert website.Likeness("Quantum Strides LLC", [SHARED], OTHERS).score("Quantum Strides: yoga") == 0
    assert website.Likeness("Acme", [SHARED], []).score(SHARED) == 0  # nothing to compare with


@pytest.mark.parametrize(("url", "html", "expected"), [
    ("https://jobs.ashbyhq.com/acme/1", '<script>{"publicWebsite":"https://www.acme.club/"}</script>', "https://acme.club/"),
    ("https://jobicy.com/jobs/1", '<script type="application/ld+json">{"hiringOrganization":{"sameAs":"https:\\/\\/acme.club\\/"}}</script>', "https://acme.club/"),
    ("https://jobs.lever.co/acme/1", '<a href="https://www.linkedin.com/company/acme">in</a><a href="https://www.lever.co/">Lever</a><a href="https://acme.club">Home</a>', "https://acme.club/"),
    ("https://weworkremotely.com/remote-jobs/1", '<script type="application/ld+json">{"sameAs":"https://weworkremotely.com"}</script><a href="https://sponsor.com">Ad</a>', None),
])
async def test_website_named_on_a_job_board(infra, settings, web, url, html, expected):
    web.get(url).respond(html=html)
    async with httpx.AsyncClient() as client:
        assert await website.website_on_board(url, Fetcher(settings, client)) == expected


async def test_a_name_ending_in_ai_is_looked_up_at_that_ending(infra, settings, web):
    web.get("https://hypeon.ai/").respond(html=f"<title>HypeOn AI</title>{SHARED}")
    web.get(url__regex=r"https://hypeon-?ai\..*").respond(404)
    async with httpx.AsyncClient() as client:
        assert await website.find_website("HypeOn AI", [], [], [], website.Likeness("HypeOn AI", [SHARED], OTHERS), Fetcher(settings, client)) == ("https://hypeon.ai/", True)
    assert resembles("Observe.AI", "https://www.observe.ai/careers")


async def test_an_app_that_was_updated_but_not_restarted_says_so(api, queued, monkeypatch, settings):
    await searched(api, queued, monkeypatch, settings)
    job = (await api.get("/jobs")).json()["items"][0]

    async def no_table(*_, **__):
        raise ProgrammingError("", {}, UndefinedTable())

    monkeypatch.setattr("app.api.jobs.claim", no_table)
    answer = await api.post(f"/jobs/{job['id']}/contacts")
    assert answer.status_code == 503 and "restart" in answer.json()["detail"]


async def test_placeholder_companies_are_not_guessed(infra, settings, web):
    async with httpx.AsyncClient() as client:
        assert await website.find_website("Stealth startup", [], [], [], website.Likeness("Stealth startup", [], []), Fetcher(settings, client)) == (None, False)


async def test_a_failed_lookup_is_reported_and_robots_are_obeyed(api, queued, monkeypatch, settings, web):
    companies = await searched(api, queued, monkeypatch, settings, description_html=LONG + "<p>https://acme.com/about</p>")
    web.get(path="/robots.txt").respond(text="User-agent: *\nDisallow: /")
    page = web.get(f"{SITE}/").respond(html="hr@acme.com")
    await look_up(companies, settings)
    async with session_scope() as db:
        row = (await db.execute(select(CompanyContacts))).scalar_one()
    assert (row.status, row.items, row.website) == ("done", [], f"{SITE}/") and not page.called

    async def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(service, "find_website", broken)
    await look_up(companies, settings)
    async with session_scope() as db:
        assert (await db.execute(select(CompanyContacts.status))).scalar_one() == "failed"


async def test_a_lookup_whose_worker_died_can_be_claimed_again(infra):
    async with session_scope() as db:
        assert await claim(db, {"acme": "Acme"}) == ["acme"] and await claim(db, {"acme": "Acme"}) == []
        await db.execute(update(CompanyContacts).values(started_at=datetime.now(UTC) - timedelta(hours=1)))
        assert await claim(db, {"acme": "Acme"}) == ["acme"]


async def test_slow_sites_keep_what_was_found(infra):
    async def read(url):
        return url, "<a href='/contact'>Contact</a> info@acme.com"

    assert (await website.read_site([f"{SITE}/"], read, None, seconds=0)) == ([], 0)
    contacts, pages = await website.read_site([f"{SITE}/"], read, None, max_pages=1)
    assert pages == 1 and brief(contacts) == [("email", "info@acme.com", False)]

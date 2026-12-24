"""Crawling one careers page the user pasted. No test reaches the internet."""
import asyncio
import json

import httpx
import pytest
import respx

from app.schemas.jobs_internal import SearchQuery
from app.services.crawling.browser import Browser, BrowserUnavailable, Rendered
from app.services.crawling.fetcher import Fetcher, FetchError
from app.services.discovery.engine import run_session
from app.sources import career_page
from app.sources.career_page import CareerPage, find_boards
from tests.conftest import sign_up
from tests.factories import criteria
from tests.test_engine import load

pytestmark = pytest.mark.usefixtures("infra")
SITE = "https://acme.example"
DETAILS = "<p>Responsibilities: build APIs in Python.</p><p>Requirements: 2+ years of experience with Django.</p><p>Full-time. Apply by email.</p>" + "<p>We make useful things.</p>" * 8


def job_html(title, extra="", heading=None):
    return f"<html><head><title>{title} | Acme</title></head><body><nav><a href='/careers/x'>x</a></nav><main><h1>{heading or title}</h1>{extra}{DETAILS}</main></body></html>"


def posting(title, **values):
    return {"@context": "https://schema.org", "@type": "JobPosting", "title": title, "description": DETAILS, "hiringOrganization": {"name": "Acme"}} | values


def ld(*postings):
    return "".join(f"<script type='application/ld+json'>{json.dumps(p)}</script>" for p in postings)


@pytest.fixture
def web(monkeypatch):
    async def no_wait(*_):
        pass

    class NoBrowser:
        def __init__(self, *_):
            pass

        async def __aenter__(self):
            raise BrowserUnavailable

        async def __aexit__(self, *_):
            pass

    monkeypatch.setattr(Fetcher, "_wait_turn", no_wait)
    monkeypatch.setattr(career_page, "Browser", NoBrowser)
    with respx.mock(assert_all_called=False) as router:
        router.get(path="/robots.txt").mock(side_effect=lambda request: httpx.Response(200, text="User-agent: *\nDisallow: /") if request.url.host == "closed.example" else httpx.Response(404))
        yield router


async def crawl(settings, url=f"{SITE}/careers"):
    async with httpx.AsyncClient(follow_redirects=True) as client:
        adapter = CareerPage(Fetcher(settings, client), settings, url)
        raws = [await adapter.fetch_job_details(r) async for r in adapter.search_jobs(SearchQuery(role="x", titles=()))]
        return adapter, {r.url: adapter.normalize_job(r) for r in raws}


async def test_follows_job_links_and_reads_pages_without_structured_data(web, settings):
    web.get(f"{SITE}/careers?page=2").respond(html="<h1>Work at Acme</h1><a href='/careers/second'>QA Engineer</a><a href='/careers?page=1'>1</a>")
    web.get(f"{SITE}/careers?page=1").respond(html="<a href='/careers/backend'>Backend Developer</a>")
    web.get(f"{SITE}/careers").respond(html="""<meta property="og:site_name" content="Acme Careers"><h1>Work at Acme</h1>
        <nav><a href="/careers/nav-only">Careers</a></nav>
        <a href="/careers/backend"><h3>Backend Developer</h3><span>Kochi</span></a> <a href="/careers/backend">Apply now</a>
        <a href="/careers/banner">Data Analyst</a> <a href="/careers/structured">See details</a>
        <a href="/careers/life-at-acme">Life at Acme</a> <a href="/careers/gone">Old job</a> <a href="/careers/jobs.xml">Feed</a>
        <a href="/pricing">Pricing</a> <a href="https://other.example/jobs/1">Elsewhere</a> <a href="/careers?page=2">2</a>""")
    web.get(f"{SITE}/careers/backend").respond(html=job_html("Backend Developer", "<span class='job-location'>Location: Kochi, India</span>"))
    web.get(f"{SITE}/careers/banner").respond(html=job_html("ignored", "<i class='location'>Pune</i><i class='location'>Delhi</i>", heading="Work at Acme"))
    web.get(f"{SITE}/careers/structured").respond(html=ld(posting("Designer", hiringOrganization=None)))
    web.get(f"{SITE}/careers/life-at-acme").respond(html=job_html("Our people matter"))
    web.get(f"{SITE}/careers/second").respond(html=job_html("QA Engineer"))
    web.get(f"{SITE}/careers/gone").respond(404)
    adapter, jobs = await crawl(settings)
    assert {u.removeprefix(f"{SITE}/careers/"): (j.title, j.company, j.location) for u, j in jobs.items()} == {
        "backend": ("Backend Developer", "Acme", "Kochi, India"), "banner": ("Data Analyst", "Acme", None),  # two places: neither can be trusted
        "structured": ("Designer", "Acme", None), "second": ("QA Engineer", "Acme", None)}
    job = jobs[f"{SITE}/careers/backend"]
    assert job.experience_min == 2 and "Python" in job.required_skills + job.mentioned_skills and "<" not in job.description
    assert adapter.warnings == ["1 linked page could not be opened"]


async def test_uses_the_public_api_of_a_job_board_on_the_page(web, settings):
    web.get(f"{SITE}/careers").respond(html='<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>')
    listing = {"id": 5, "absolute_url": "https://boards.greenhouse.io/acme/jobs/5", "title": "Python Developer", "location": {"name": "Pune, India"}, "updated_at": "1"}
    web.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").respond(json={"jobs": [listing]})
    web.get(url__startswith="https://boards-api.greenhouse.io/v1/boards/acme/jobs/5").respond(json=listing | {"company_name": "Acme", "content": DETAILS})
    _, jobs = await crawl(settings)
    [job] = jobs.values()
    assert (job.source_key, job.external_id, job.title) == ("greenhouse", "acme:5", "Python Developer")  # the same key as in a normal search, so no duplicate


@pytest.mark.parametrize("text, expected", [
    ("https://boards.greenhouse.io/acme/jobs/1", ["acme"]), ("https://job-boards.eu.greenhouse.io/acme", ["acme"]), ("https://boards.greenhouse.io/embed/job_board?for=acme", ["acme"]),
    ("https://jobs.lever.co/acme/123", ["acme"]), ("https://jobs.ashbyhq.com/acme", ["acme"]), ("https://acme.example/greenhouse", [])])
def test_finds_job_boards(text, expected):
    assert [slug for _, slug in find_boards(text)] == expected


async def test_list_summaries_are_replaced_by_the_linked_pages(web, settings):
    short = [{"@type": "JobPosting", "title": t, "description": "Join us."} for t in ("Engineer", "Engineer", "Writer", "Chef")]
    web.get(f"{SITE}/jobs").respond(html=ld(*short) + "<a href='/jobs/1'>Engineer</a><a href='/jobs/2'>Engineer</a><a href='/jobs/3'>Writer</a>")
    web.get(f"{SITE}/jobs/1").respond(html=ld(posting("Engineer")))
    web.get(f"{SITE}/jobs/2").respond(html=ld(posting("Engineer")))
    web.get(f"{SITE}/jobs/3").respond(500)
    _, jobs = await crawl(settings, f"{SITE}/jobs")
    assert {u: (j.title, len(j.description) > 100) for u, j in jobs.items()} == {
        f"{SITE}/jobs/1": ("Engineer", True), f"{SITE}/jobs/2": ("Engineer", True), f"{SITE}/jobs/3": ("Writer", False), f"{SITE}/jobs": ("Chef", False)}


async def test_the_link_of_a_single_job_works_too(web, settings):
    web.get(f"{SITE}/jobs/writer").respond(html=job_html("Writer") + "<a href='/jobs'>All jobs</a>")
    web.get(f"{SITE}/jobs").respond(html="<p>Nothing else</p>")
    _, jobs = await crawl(settings, f"{SITE}/jobs/writer")
    assert [j.title for j in jobs.values()] == ["Writer"]


async def test_says_why_nothing_was_found(web, settings):
    web.get(f"{SITE}/careers").respond(html="<div id=root></div>")
    adapter, jobs = await crawl(settings)
    assert not jobs and "JavaScript" in adapter.warnings[0] and "No jobs were recognised" in adapter.warnings[1]
    page = web.get("https://closed.example/careers").respond(html="secret")
    with pytest.raises(FetchError, match="robots.txt"):
        await crawl(settings, "https://closed.example/careers")
    assert not page.called


async def test_falls_back_to_the_browser(web, settings, monkeypatch):
    class FakeBrowser:
        def __init__(self, *_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def open(self, url):
            return Rendered(url, "<a href='/careers/dev'>Developer</a>" if url.endswith("/careers") else job_html("Developer"), [])

    monkeypatch.setattr(career_page, "Browser", FakeBrowser)
    web.get(url__startswith=f"{SITE}/careers").respond(html="<div id=root></div>")
    adapter, jobs = await crawl(settings)
    assert [j.title for j in jobs.values()] == ["Developer"] and not adapter.warnings


async def test_a_page_in_the_browser_cannot_reach_internal_addresses(settings):
    hits = []

    async def serve(reader, writer):
        hits.append(await reader.read(200))
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    inside = f"127.0.0.1:{server.sockets[0].getsockname()[1]}"
    page = f"""<body><iframe src="http://{inside}/frame"></iframe><script>
        const say = t => document.body.append(t + ' ');
        fetch('https://site.example/redirect').then(() => say('leaked'), () => say('redirect-blocked'));
        new WebSocket('ws://{inside}/').onerror = () => say('socket-blocked');
        fetch('https://site.example/data').then(r => r.text()).then(say);</script>"""

    def answer(request):
        assert request.url.host == "site.example"
        return {"/redirect": httpx.Response(302, headers={"Location": f"http://{inside}/"}), "/data": httpx.Response(200, text="data-loaded")}.get(
            request.url.path, httpx.Response(200, html=page))

    try:
        async with server, Browser(settings, httpx.MockTransport(answer)) as browser:
            html = (await browser.open("https://site.example/")).html
    except BrowserUnavailable:
        pytest.skip("no browser installed")
    text = html.rpartition("</script>")[2]
    assert all(word in text for word in ("redirect-blocked", "socket-blocked", "data-loaded")) and "leaked" not in text and not hits


async def test_crawl_through_the_api(api, anon, queued, web, settings):
    assert (await api.post("/search/page", json={"url": "acme.example/careers"})).status_code == 409  # nothing to compare the jobs with yet
    for bad in ("nonsense", "http://127.0.0.1/", "https://www.linkedin.com/jobs", "ftp://acme.example/x"):
        refused = await api.post("/search/page", json={"url": bad})
        assert refused.status_code == 422 and refused.json()["errors"][0]["field"] == "url", bad
    normal = (await api.post("/search/start", json={"criteria": criteria(excluded_companies=["Acme"]).model_dump()})).json()
    first = await api.post("/search/page", json={"url": " acme.example/careers "})
    again = await api.post("/search/page", json={"url": "https://acme.example/careers"})
    assert first.status_code == 202 and first.json()["id"] == again.json()["id"] and len(queued) == 2
    assert first.json()["trigger"] == "page" and first.json()["criteria"]["page_url"] == "https://acme.example/careers" and first.json()["profile_id"] == normal["profile_id"]

    web.get(f"{SITE}/careers").respond(html="<a href='/careers/1'>Backend Developer</a><a href='/careers/2'>Head Chef</a>")
    web.get(f"{SITE}/careers/1").respond(html=job_html("Backend Developer"))
    web.get(f"{SITE}/careers/2").respond(html=job_html("Head Chef"))
    async with httpx.AsyncClient() as client:
        await run_session(queued[1], settings, Fetcher(settings, client))
    session, runs, _ = await load(queued[1])
    assert session.status == "completed" and list(runs) == ["career_pages"] and session.jobs_found == 2  # every job is kept, also ones a search would leave out
    results = (await api.get(f"/search/{queued[1]}/results")).json()["items"]
    assert [j["title"] for j in results] == ["Backend Developer", "Head Chef"] and results[0]["match"]["score"] > results[1]["match"]["score"]

    # The two kinds of history stay apart, and a running page does not block a search with the same criteria.
    assert [s["id"] for s in (await api.get("/search")).json()] == [normal["id"]]
    assert [s["id"] for s in (await api.get("/search?kind=page")).json()] == [queued[1]]
    anon.headers.update(await sign_up(anon, "other@example.com"))
    assert (await anon.get(f"/search/{queued[1]}")).status_code == 404


async def test_a_page_that_cannot_be_read_is_a_failed_crawl(api, queued, web, settings):
    await api.post("/search/start", json={"criteria": criteria().model_dump()})
    await api.post("/search/page", json={"url": f"{SITE}/careers"})
    web.get(f"{SITE}/careers").respond(404)
    async with httpx.AsyncClient() as client:
        await run_session(queued[1], settings, Fetcher(settings, client))
    session, runs, _ = await load(queued[1])
    assert session.status == "failed" and "acme.example" in runs["career_pages"].message
    health = {s["key"]: s for s in (await api.get("/sources")).json()}["career_pages"]
    assert health["consecutive_failures"] == 0  # one user's bad link says nothing about the source

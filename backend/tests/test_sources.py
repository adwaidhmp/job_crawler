"""Each adapter against mocked responses in the shape the real service returns."""
import httpx
import pytest
import respx

from app.core.redis import get_redis
from app.schemas.jobs_internal import SearchQuery
from app.services.crawling.fetcher import Fetcher, FetchError
from app.sources.base import SourceAdapter, all_sources
from app.sources.hacker_news import HackerNewsHiring
from app.sources.web_pages import job_postings, raw_from_posting

QUERY = SearchQuery(role="Python Backend Developer", titles=("Python Backend Developer", "Python Developer"), skills=("Python",), countries=("India",))
HTML = "<p>Requirements: 2+ years of experience with Python and Django</p>"
pytestmark = pytest.mark.usefixtures("infra")


@pytest.fixture
def web():
    with respx.mock(assert_all_called=False) as router:
        yield router


async def collect(key, settings, **overrides):
    settings = settings.model_copy(update=overrides)
    async with httpx.AsyncClient() as client:
        adapter: SourceAdapter = all_sources()[key](Fetcher(settings, client), settings)
        raws = [await adapter.fetch_job_details(r) async for r in adapter.search_jobs(QUERY)]
        return adapter, [adapter.normalize_job(r) for r in raws]


def test_every_source_describes_itself():
    for key, cls in all_sources().items():
        assert key == cls.info.key and cls.info.access_notes and cls.info.homepage.startswith("https://")


async def test_remoteok(web, settings):
    web.get("https://remoteok.com/api").respond(json=[{"legal": "terms"}, {
        "id": "9", "url": "https://remoteOK.com/remote-jobs/9", "position": "Python Developer", "company": "Acme", "location": "US Only", "tags": ["python"],
        "description": HTML, "salary_min": 0, "salary_max": 0, "epoch": 1797840005, "company_logo": ""}])
    _, [job] = await collect("remoteok", settings)
    assert (job.work_mode, job.remote_scope, job.countries) == ("remote", "restricted", ["United States"])
    assert job.salary_min is None and job.salary_currency is None and job.company_logo is None
    assert job.experience_min == 2 and job.required_skills == ["Python", "Django"]


async def test_remotive_is_cached_between_searches(web, settings):
    route = web.get("https://remotive.com/api/remote-jobs").respond(json={"jobs": [{
        "id": 5, "url": "https://remotive.com/remote-jobs/x-5", "title": "Backend Engineer", "company_name": "Beta", "job_type": "full_time", "tags": [],
        "candidate_required_location": "Worldwide", "publication_date": "2026-12-18T17:17:18", "description": HTML}]})
    _, [job] = await collect("remotive", settings)
    await collect("remotive", settings)
    assert job.remote_scope == "worldwide" and job.employment_type == "full_time" and job.posted_at.tzinfo
    assert route.call_count == 1


async def test_arbeitnow_paginates_and_keeps_earlier_pages_when_one_fails(web, settings):
    item = {"slug": "a-1", "url": "https://www.arbeitnow.com/jobs/a-1", "title": "Python Developer", "company_name": "Gamma", "location": "Berlin", "remote": False,
            "tags": ["IT"], "job_types": ["Unbefristeter arbeitsvertrag"], "created_at": 1797926448, "description": HTML}
    web.get("https://www.arbeitnow.com/api/job-board-api", params={"page": 1}).respond(json={"data": [item], "links": {"next": "x"}})
    web.get("https://www.arbeitnow.com/api/job-board-api", params={"page": 2}).respond(500)
    adapter, [job] = await collect("arbeitnow", settings)
    assert job.work_mode == "onsite" and job.employment_type == "full_time"
    assert "page 2" in adapter.warnings[0]


async def test_himalayas(web, settings):
    job_url = "https://himalayas.app/companies/delta/jobs/python-dev"
    pages = {"1": [{"guid": job_url, "applicationLink": job_url, "title": "Python Dev", "companyName": "Delta", "locationRestrictions": ["India"], "seniority": ["Entry-level"],
                    "employmentType": "Full Time", "minSalary": 900000, "maxSalary": 1200000, "currency": "INR", "salaryPeriod": "annual", "pubDate": 1797928869,
                    "expiryDate": 1803112868, "description": HTML, "parentCategories": ["Engineering"]}]}
    web.get(url__startswith="https://himalayas.app/jobs/api/search").mock(side_effect=lambda r: httpx.Response(200, json={"jobs": pages.get(r.url.params["page"], [])}))
    web.get("https://himalayas.app/jobs/api/companies/delta/jobs/python-dev").respond(410)
    adapter, jobs = await collect("himalayas", settings)
    assert jobs[0].countries == ["India"] and jobs[0].seniority == "junior" and jobs[0].salary_period == "year" and jobs[0].expires_at
    async with httpx.AsyncClient() as client:
        adapter.fetcher = Fetcher(settings, client)
        assert await adapter.check_open(job_url) is False
        assert await adapter.check_open("https://evil.example/x") is None


async def test_jobicy_treats_404_as_no_results(web, settings):
    web.get("https://jobicy.com/api/jobs", params={"tag": "Python"}).respond(json={"hasMore": False, "nextCursor": None, "jobs": [{
        "id": 7, "url": "https://jobicy.com/jobs/7-x", "jobTitle": "Python Engineer", "companyName": "Eps", "jobGeo": "Anywhere", "jobType": ["Full-Time"],
        "salaryMin": 100, "salaryMax": 200, "salaryCurrency": "USD", "salaryPeriod": "hourly", "jobDescription": HTML, "pubDate": "2026-12-22T04:25:56+00:00"}]})
    web.get("https://jobicy.com/api/jobs", params={"tag": "Python Backend Developer"}).respond(404)
    _, [job] = await collect("jobicy", settings)
    assert job.remote_scope == "worldwide" and job.salary_period == "hour"


async def test_weworkremotely_feed(web, settings):
    rss = """<?xml version="1.0"?><rss><channel><item><title>Zeta : Backend Engineer</title><region>Anywhere in the World</region><skills>Python, Docker</skills>
      <type>Full-Time</type><description>&lt;p&gt;Hi&lt;/p&gt;</description><pubDate>Mon, 21 Dec 2026 10:00:00 +0000</pubDate><guid>https://weworkremotely.com/remote-jobs/z</guid>
      <link>https://weworkremotely.com/remote-jobs/z</link></item><item><title>No link</title></item></channel></rss>"""
    web.get(url__startswith="https://weworkremotely.com/categories/remote-back-end").respond(text=rss)
    web.get(url__startswith="https://weworkremotely.com/categories/remote-full-stack").respond(503)
    adapter, [job] = await collect("weworkremotely", settings)
    assert (job.company, job.title, job.remote_scope) == ("Zeta", "Backend Engineer", "worldwide")
    assert set(job.mentioned_skills) == {"Python", "Docker"} and len(adapter.warnings) == 1


async def test_greenhouse_reads_details_and_reports_missing_boards(web, settings):
    base = "https://boards-api.greenhouse.io/v1/boards"
    web.get(f"{base}/acme/jobs").respond(json={"jobs": [{"id": 11, "title": "Backend Engineer", "absolute_url": "https://acme.com/jobs?gh_jid=11", "location": {"name": "Pune, India"},
                                                         "company_name": "Acme", "updated_at": "v1", "first_published": "2026-12-01T00:00:00Z"}]})
    web.get(f"{base}/gone/jobs").respond(404)
    web.get(url__startswith=f"{base}/acme/jobs/11").respond(json={"content": "&lt;p&gt;3+ years of Python experience&lt;/p&gt;", "departments": [{"name": "Eng"}]})
    adapter, [job] = await collect("greenhouse", settings, greenhouse_boards=["acme", "gone"])
    assert job.external_id == "acme:11" and job.experience_min == 3 and job.countries == ["India"]
    assert adapter.warnings == ["gone: boards-api.greenhouse.io has no such page or board"]
    with pytest.raises(FetchError):
        await collect("greenhouse", settings, greenhouse_boards=["gone"])


async def test_lever_and_ashby(web, settings):
    web.get(url__startswith="https://api.lever.co/v0/postings/acme").respond(json=[{
        "id": "l1", "text": "Python Developer", "hostedUrl": "https://jobs.lever.co/acme/l1", "applyUrl": "https://jobs.lever.co/acme/l1/apply", "country": "IN", "workplaceType": "hybrid",
        "categories": {"location": "Whitefield", "commitment": "Full-time"}, "createdAt": 1796910160012, "description": "<p>Hi</p>", "lists": [{"text": "Requirements", "content": "<li>Django</li>"}]}])
    _, [lever] = await collect("lever", settings, lever_boards=["acme"])
    assert lever.countries == ["India"] and lever.work_mode == "hybrid" and lever.required_skills == ["Django"]
    web.get(url__startswith="https://api.ashbyhq.com/posting-api/job-board/acme").respond(json={"jobs": [
        {"id": "a1", "title": "Backend Engineer", "jobUrl": "https://jobs.ashbyhq.com/acme/a1", "location": "Remote", "isRemote": True, "employmentType": "FullTime", "descriptionHtml": HTML,
         "compensation": {"summaryComponents": [{"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 1e5, "maxValue": 2e5}]}},
        {"id": "a2", "title": "Hidden", "jobUrl": "https://jobs.ashbyhq.com/acme/a2", "isListed": False}]})
    _, [ashby] = await collect("ashby", settings, ashby_boards=["acme"])
    assert ashby.salary_max == 2e5 and ashby.employment_type == "full_time" and ashby.remote_scope is None


def test_hacker_news_header():
    parse = HackerNewsHiring.parse_header
    assert parse("Acme (https://acme.com) | Backend Engineer | REMOTE (US) | Full-time<p>Text")["company"] == "Acme"
    assert parse("Acme | Backend Engineer | REMOTE (US)")["location"] == "REMOTE (US)"
    assert parse("Hi team, I am excited to apply") is None
    assert parse("Acme | We are growing | Berlin") is None  # no recognisable job title


async def test_keyed_sources_are_skipped_without_credentials(web, settings):
    for key in ("adzuna", "jooble", "web_search"):
        status = all_sources()[key](None, settings).get_source_status()
        assert not status.available and "Needs credentials" in status.reason
    disabled = settings.model_copy(update={"sources_disabled": ["remoteok"]})
    assert not all_sources()["remoteok"](None, disabled).get_source_status().available


async def test_adzuna_and_jooble(web, settings):
    from pydantic import SecretStr
    web.get(url__startswith="https://api.adzuna.com/v1/api/jobs/in/search/1").respond(json={"results": [{
        "id": "3", "title": "<strong>Python</strong> Developer", "redirect_url": "https://www.adzuna.in/land/ad/3", "company": {"display_name": "Eta"}, "location": {"display_name": "Pune", "area": ["India"]},
        "salary_min": 500000, "salary_max": 500000, "salary_is_predicted": "1", "description": "Python work", "created": "2026-12-20T00:00:00Z"}]})
    _, jobs = await collect("adzuna", settings, adzuna_app_id="id", adzuna_app_key=SecretStr("key"))
    assert jobs[0].title == "Python Developer" and jobs[0].salary_min is None  # an estimate is not a disclosed salary
    web.post("https://jooble.org/api/secret-key").mock(side_effect=[httpx.Response(200, json={"jobs": [{
        "id": 4, "title": "Python Developer", "link": "https://jooble.org/jdp/4", "company": "Theta", "location": "Chennai", "snippet": "Django", "type": "Full-time",
        "updated": "2026-12-20T00:00:00"}]})] + [httpx.Response(200, json={"jobs": []})] * 5)
    _, jobs = await collect("jooble", settings, jooble_api_key=SecretStr("secret-key"))
    assert jobs[0].countries == ["India"]
    web.post("https://jooble.org/api/other-key").respond(403)
    with pytest.raises(FetchError) as error:
        await collect("jooble", settings, jooble_api_key=SecretStr("other-key"))
    assert "other-key" not in str(error.value)


async def test_web_search_obeys_robots_and_never_opens_prohibited_sites(web, settings):
    from pydantic import SecretStr
    page = """<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"JobPosting","title":"Python Developer","description":"<p>Django</p>",
      "hiringOrganization":{"name":"Iota"},"jobLocation":{"address":{"addressLocality":"Pune","addressCountry":"IN"}},"employmentType":"FULL_TIME","datePosted":"2026-12-20",
      "baseSalary":{"currency":"INR","value":{"minValue":800000,"maxValue":900000,"unitText":"YEAR"}}}]}</script>"""
    web.get(url__startswith="https://api.search.brave.com/").respond(json={"web": {"results": [
        {"url": "https://iota.example/jobs/python-developer"}, {"url": "https://blocked.example/jobs/1"}, {"url": "https://in.linkedin.com/jobs/view/1"}]}})
    web.get("https://iota.example/robots.txt").respond(404)
    web.get("https://iota.example/jobs/python-developer").respond(text=page)
    web.get("https://blocked.example/robots.txt").respond(text="User-agent: *\nDisallow: /jobs")
    adapter, [job] = await collect("web_search", settings, brave_search_api_key=SecretStr("k"))
    assert (job.company, job.salary_max, job.employment_type) == ("Iota", 900000, "full_time")
    assert not any("linkedin" in str(c.request.url) or str(c.request.url).startswith("https://blocked.example/jobs") for c in web.calls)
    assert "robots.txt" in adapter.warnings[0]


def test_json_ld_edge_cases():
    assert job_postings("<script type='application/ld+json'>{broken</script>") == []
    posting = {"@type": "JobPosting", "title": "Dev", "url": "https://other.example/x"}
    assert raw_from_posting(posting, "https://site.example/jobs/1").url == "https://site.example/jobs/1"  # a foreign URL is not trusted
    assert raw_from_posting({"@type": "JobPosting"}, "https://site.example") is None


async def test_one_broken_board_does_not_stop_the_others(web, settings):
    base = "https://boards-api.greenhouse.io/v1/boards"
    boards = [f"b{i}" for i in range(9)]
    for i, board in enumerate(boards):
        job = {"id": i, "title": "Backend Engineer", "absolute_url": f"https://x.com/{i}", "location": {"name": "Pune"}, "company_name": board}
        web.get(f"{base}/{board}/jobs").respond(json={"jobs": "broken"} if i == 4 else {"jobs": [job]})
        web.get(url__startswith=f"{base}/{board}/jobs/").respond(json={"content": HTML})
    adapter, jobs = await collect("greenhouse", settings, greenhouse_boards=boards)
    assert [j.company for j in jobs] == [b for b in boards if b != "b4"]
    assert adapter.warnings == ["b4: unexpected data"]


async def test_rippling_joins_the_places_of_a_job(web, settings):
    base = "https://api.rippling.com/platform/api/ats/v1/board/acme/jobs"
    row = {"uuid": "u1", "name": "Python Engineer", "url": "https://ats.rippling.com/acme/jobs/u1", "department": {"label": "Eng"}}
    web.get(base).respond(json=[row | {"workLocation": {"label": "Austin, TX"}}, row | {"workLocation": {"label": "Bengaluru, India"}}])
    web.get(f"{base}/u1").respond(json={"description": {"company": "<p>About us</p>", "role": HTML}, "workLocations": ["Austin, TX", "Bengaluru, India"],
                                        "employmentType": {"label": "SALARIED_FT", "id": "Salaried, full-time"}, "companyName": "Acme Inc.",
                                        "createdOn": "2026-11-16T10:18:46.854000-08:00", "department": {"name": "Engineering"}})
    _, [job] = await collect("rippling", settings, rippling_boards=["acme"])
    assert "India" in job.countries and job.company == "Acme Inc." and job.employment_type == "full_time" and job.experience_min == 2 and job.posted_at


async def test_workable(web, settings):
    web.get(url__startswith="https://apply.workable.com/api/v1/widget/accounts/acme").respond(json={"name": "Acme", "jobs": [{
        "title": "Backend Developer", "shortcode": "AB1", "url": "https://apply.workable.com/j/AB1", "application_url": "https://apply.workable.com/j/AB1/apply",
        "employment_type": "Full-time", "telecommuting": False, "city": "Bengaluru", "state": "Karnataka", "country": "India", "published_on": "2026-12-01", "description": HTML}]})
    _, [job] = await collect("workable", settings, workable_boards=["acme"])
    assert job.company == "Acme" and job.countries == ["India"] and job.work_mode is None and job.apply_url.endswith("/apply")


async def test_four_day_week_filters_by_country_and_reads_every_page(web, settings):
    item = {"id": "i1", "title": "Python Developer", "url": "https://4dayweek.io/job/x", "description": "### Requirements\n\n- **2+ years** of experience with Python\n- C++ & <b>",
            "level": "entry", "work_arrangement": "hybrid", "locations": [{"city": "Pune", "country": "India"}], "stack": [{"name": "Django"}], "posted_at": "2026-12-21T04:50:42Z",
            "salary_min": 120000000, "salary_max": 180000000, "salary_currency": "INR", "salary_period": "year", "company": {"name": "Acme", "website": "https://acme.com"}}
    remote = {"id": "i2", "title": "Backend Engineer", "url": "https://4dayweek.io/job/y", "work_arrangement": "remote", "company": {"name": "Beta"}}
    route = web.get(url__startswith="https://4dayweek.io/api/v2/jobs").mock(side_effect=lambda r: httpx.Response(200, json={
        "data": [item] if r.url.params["page"] == "1" else [remote], "has_more": r.url.params["page"] == "1"}))
    _, [first, second] = await collect("fourdayweek", settings)
    assert route.calls[0].request.url.params["country"] == "India" and route.calls[0].request.url.params["category"] == "engineering,data"
    assert (first.salary_min, first.salary_period, first.seniority, first.work_mode) == (1200000, "year", "junior", "hybrid")
    assert first.experience_min == 2 and first.required_skills == ["Python", "C++"] and "Django" in first.mentioned_skills and "*" not in first.description
    assert second.countries == ["India"] and second.remote_scope == "restricted" and second.salary_min is None


async def test_open_feeds(web, settings):
    rss = '<?xml version="1.0"?><rss><channel>{}</channel></rss>'
    web.get("https://www.realworkfromanywhere.com/rss.xml").respond(text=rss.format(
        "<item><title><![CDATA[Engineer at Scale at Acme]]></title><link>https://www.realworkfromanywhere.com/jobs/1</link><author>Acme</author>"
        f"<description><![CDATA[{HTML}]]></description><pubDate>Thu, 17 Dec 2026 14:55:01 GMT</pubDate></item>"))
    _, [job] = await collect("realworkfromanywhere", settings)
    assert (job.title, job.company, job.remote_scope) == ("Engineer at Scale", "Acme", "worldwide") and job.posted_at.day == 17

    web.get("https://www.python.org/jobs/feed/rss/").respond(text=rss.format("".join(
        f"<item><title>{t}</title><link>https://www.python.org/jobs/{i}/</link><description>{place}\n&lt;p&gt;Django&lt;/p&gt;</description></item>"
        for i, (t, place) in enumerate([("Intern (Python, Web), Nestack Technologies Pvt Ltd", "Hyderabad, Telangana, India"), ("Engineer, Acme, Inc.", "Remote, Remote, Europe")]))))
    _, [intern, engineer] = await collect("pythonorg", settings)
    assert (intern.title, intern.company, intern.countries) == ("Intern (Python, Web)", "Nestack Technologies Pvt Ltd", ["India"])
    assert (engineer.title, engineer.company, engineer.work_mode) == ("Engineer", "Acme, Inc.", "remote")

    web.get("https://hasjob.co/feed").respond(text='<feed xmlns="http://www.w3.org/2005/Atom"><entry><title type="text">Backend Developer</title>'
        '<link href="https://hasjob.co/acme.in/x"/><published>2026-12-22T11:03:32+00:00</published><location>Pune</location><content type="html">'
        '&lt;p&gt;&lt;img src="l"&gt;&lt;strong&gt;&lt;a href="https://acme.in"&gt;Acme Private Limited&lt;/a&gt;&lt;/strong&gt;&lt;br/&gt;Pune&lt;/p&gt;&lt;p&gt;We use Flask&lt;/p&gt;</content></entry></feed>')
    _, [local] = await collect("hasjob", settings)
    assert (local.company, local.countries, local.description, local.work_mode) == ("Acme Private Limited", ["India"], "We use Flask", None)

    await get_redis().flushdb()  # forget the cached answer
    web.get("https://hasjob.co/feed").respond(text="")
    with pytest.raises(FetchError):
        await collect("hasjob", settings)


async def test_working_nomads(web, settings):
    web.get("https://www.workingnomads.com/api/exposed_jobs/").respond(json=[{
        "url": "https://www.workingnomads.com/job/go/1/", "title": "Data Engineer", "description": HTML, "company_name": "Acme", "category_name": "Development",
        "tags": "python,aws", "location": "Anywhere in PT, MT, CT, ET in the United States", "pub_date": "2026-12-21T14:42:35-05:00"}])
    _, [job] = await collect("workingnomads", settings)
    assert job.remote_scope == "restricted" and job.countries == ["United States"] and "AWS" in job.mentioned_skills


def test_built_in_company_lists_have_no_duplicates():
    from app.core import company_boards
    for name in ("GREENHOUSE", "LEVER", "ASHBY", "RIPPLING"):
        boards = getattr(company_boards, name).split(",")
        assert len(boards) == len(set(boards)) and all(b == b.strip() and b for b in boards), name

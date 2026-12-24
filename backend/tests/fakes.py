"""In-memory sources, so engine tests control exactly what each source does."""
import asyncio
from types import SimpleNamespace

from app.schemas.jobs_internal import RawJob, SourceStatus
from app.services.crawling.fetcher import FetchError
from app.services.matching.ai import AIBatch, AIJobAnalysis, AIMatcher, AITitles
from app.sources.base import SourceAdapter, SourceInfo, build_job
from tests.factories import LONG


def source(key: str, items: list[dict], *, fail: str | None = None, fail_after: str | None = None, delay: float = 0, unavailable: str | None = None, warn: str | None = None):
    class Fake(SourceAdapter):
        info = SourceInfo(key=key, name=key.title(), homepage=f"https://{key}.example", kind="api", access_notes="test")
        runs = 0

        def get_source_status(self):
            return SourceStatus(not unavailable, unavailable)

        async def search_jobs(self, query):
            type(self).runs += 1
            if fail == "crash":
                raise KeyError("surprise")
            if fail:
                raise FetchError(fail)
            for number, item in enumerate(items):
                await asyncio.sleep(delay)
                values = {"title": "Backend Developer", "company": "Acme", "description_html": LONG, "location": "Pune, India"} | item
                yield RawJob(str(values.pop("id", number)), f"https://{key}.example/jobs/listing-{100000 + number}", values, values["title"], values["location"])
            if warn:
                self.warnings.append(warn)
            if fail_after:
                raise FetchError(fail_after)

        def normalize_job(self, raw):
            return build_job(source_key=key, external_id=raw.external_id, url=raw.url, **raw.payload)

    return Fake


def use_sources(monkeypatch, *classes):
    registry = {c.info.key: c for c in classes}
    from app.api import misc
    from app.repositories import jobs
    from app.services.discovery import engine, monitoring
    for module in (engine, monitoring, jobs, misc):
        monkeypatch.setattr(module, "all_sources", lambda: registry)


def fake_matcher(settings, *, error: Exception | None = None, score: int = 90):
    calls = {"match": 0, "titles": 0}

    async def parse(messages, response_format, **_):
        import json
        if response_format is AITitles:
            calls["titles"] += 1
            return _reply(AITitles(titles=["Server-side Developer"]))
        calls["match"] += 1
        if error:
            raise error
        postings = json.loads(messages[1]["content"])["postings"]
        return _reply(AIBatch(jobs=[AIJobAnalysis(
            id=p["id"], skills_score=score, experience_score=None, experience_quote=None, role_score=score, location_score=None, location_quote=None, required_skills=["Python"],
            preferred_skills=[], matched_profile_skills=["Python"], explanation="AI says this fits.", concerns=[]) for p in postings]))

    async def close():
        pass

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)), close=close)
    return AIMatcher(settings, client), calls


def _reply(parsed):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))])

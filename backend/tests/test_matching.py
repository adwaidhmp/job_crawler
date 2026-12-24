import json
from types import SimpleNamespace

import httpx
import httpx2
import openai
import pytest

from app.core.config import get_settings
from app.services.matching.ai import AIBatch, AIJobAnalysis, AIMatcher, merge
from app.services.matching.rules import JobFacts, is_candidate, rule_match
from app.utils.taxonomy import parse_place
from tests.factories import criteria, listing

WEIGHTS = {"skills": 35, "experience": 25, "role": 20, "location": 10, "employment": 5, "other": 5}


def facts(**overrides) -> JobFacts:
    job = listing(**overrides)
    names = [f for f in JobFacts.__dataclass_fields__ if f not in ("required", "preferred", "mentioned")]
    return JobFacts(**{n: getattr(job, n) for n in names}, required=job.required_skills, preferred=job.preferred_skills, mentioned=job.mentioned_skills)


def component(result, key):
    return next(c for c in result.components if c.key == key)


def test_good_match_scores_high_and_is_explained():
    result = rule_match(criteria(), facts(), WEIGHTS)
    assert result.score >= 85
    assert {"Python", "Django", "FastAPI", "PostgreSQL"} <= set(result.matched_skills)
    assert "Docker" not in result.matched_skills  # in the profile, but the posting never names it
    assert "Skills" == result.breakdown(WEIGHTS)[0]["label"]
    assert sum(b["weight"] for b in result.breakdown(WEIGHTS)) == 100


def test_implied_skill_does_not_claim_the_specific_one():
    result = rule_match(criteria(skills=["FastAPI"]), facts(description_html="<p>Requirements: Python and Go developer skills</p>"), WEIGHTS)
    assert result.matched_skills == ["Python"]
    assert result.missing_skills == ["Go"]


def test_unknown_facts_are_reported_and_never_count_as_a_match():
    vague = facts(description_html="<p>Join our friendly team and help us grow.</p>", location=None)
    result = rule_match(criteria(employment_types=["full_time"]), vague, WEIGHTS)
    for key in ("skills", "experience", "location", "employment"):
        assert component(result, key).score is None
        assert component(result, key).status == "unknown"
    assert result.score < 75
    assert any("Not stated" in c for c in result.concerns)


def test_experience_gap_and_wrong_country_cap_the_score():
    senior = facts(description_html="<p>Requirements: 8+ years of experience with Python, Django, FastAPI, PostgreSQL, REST APIs, Docker</p>")
    assert rule_match(criteria(), senior, WEIGHTS).score <= 55
    abroad = facts(location="Berlin, Germany")
    result = rule_match(criteria(), abroad, WEIGHTS)
    assert result.score <= 55 and "Skip" in result.recommended_action


def test_remote_restrictions():
    us_only = facts(location="US Only", remote=True)
    assert component(rule_match(criteria(), us_only, WEIGHTS), "location").score == 0
    assert component(rule_match(criteria(), facts(location="Worldwide", remote=True), WEIGHTS), "location").score == 1
    assert component(rule_match(criteria(), facts(location="APAC", remote=True), WEIGHTS), "location").score == 1
    assert component(rule_match(criteria(locations=["Remote Worldwide"]), facts(location=None, remote=True), WEIGHTS), "location").score is None


def test_loosely_related_role_is_never_a_strong_match():
    assert rule_match(criteria(), facts(title="Data Engineer"), WEIGHTS).score <= 70


def test_weights_are_configurable():
    job = facts(title="Data Engineer")
    only_skills = rule_match(criteria(), job, WEIGHTS | {"experience": 0, "role": 0, "location": 0, "employment": 0, "other": 0})
    only_role = rule_match(criteria(), job, {k: 100 if k == "role" else 0 for k in WEIGHTS})
    assert only_skills.score > only_role.score


def test_salary_comparison_converts_currency_and_period():
    paid = facts(salary_min=50_000, salary_max=60_000, currency="INR", period="month")
    assert component(rule_match(criteria(expected_salary=600_000), paid, WEIGHTS), "other").score == 1
    assert component(rule_match(criteria(expected_salary=1_500_000), paid, WEIGHTS), "other").score == 0.1
    assert component(rule_match(criteria(expected_salary=600_000), facts(), WEIGHTS), "other").score is None


def test_candidate_filter():
    c = criteria(locations=["India", "Remote Worldwide"])
    assert is_candidate(c, "Backend Engineer", "Pune", None)
    assert is_candidate(c, "Backend Engineer", None, None)
    assert is_candidate(c, "Backend Engineer", "Worldwide", True)
    assert not is_candidate(c, "Backend Engineer", "Cologne", False)
    assert not is_candidate(c, "Backend Engineer", "US Only", True)
    assert not is_candidate(c, "Sales Manager", "Pune", None)
    assert parse_place("Cologne").countries == ("Germany",)


def analysis(**overrides) -> AIJobAnalysis:
    values = dict(id=1, skills_score=95, experience_score=90, experience_quote="1-2 years of experience", role_score=95, location_score=100, location_quote="Bengaluru",
                  required_skills=["Python", "PostgreSQL"], preferred_skills=[], matched_profile_skills=["Python"], explanation="You fit this backend role.", concerns=[])
    return AIJobAnalysis(**values | overrides)


def test_ai_claims_without_evidence_are_dropped():
    job = facts(description_html="<p>We need a Python developer for our backend. Friendly team.</p>")
    c = criteria()
    base = rule_match(c, job, WEIGHTS)
    result = merge(c, job, base, analysis(experience_quote="at least 7 years required", required_skills=["Python", "COBOL"], matched_profile_skills=["Python", "Docker", "Rust"]), WEIGHTS)
    assert component(result, "experience").score is None  # the quote is not in the posting
    assert "COBOL" not in result.missing_skills
    assert result.matched_skills == ["Python"]
    assert result.explanation == "You fit this backend role."


def test_ai_cannot_lift_a_stated_mismatch():
    job = facts(description_html="<p>8+ years of experience with Python required</p>", location="Berlin, Germany")
    c = criteria()
    result = merge(c, job, rule_match(c, job, WEIGHTS), analysis(experience_quote="8+ years of experience", location_quote="Berlin"), WEIGHTS)
    assert result.score <= 55


def _client(handler):
    async def parse(**kwargs):
        return handler(**kwargs)

    async def close():
        pass

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)), close=close)


def reply(parsed):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))])


async def test_analyze_all_survives_a_failing_batch():
    calls = []

    def handler(messages, response_format, **_):
        calls.append(1)
        if len(calls) == 2:
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com"))
        return reply(AIBatch(jobs=[analysis(id=i) for i in range(20)]))

    settings = get_settings().model_copy(update={"ai_batch_size": 2, "ai_concurrency": 1})
    seen = {}

    async def on_batch(result):
        seen.update(result)

    status = await AIMatcher(settings, _client(handler)).analyze_all(criteria(), [(i, facts()) for i in range(6)], on_batch)
    assert status == "partial"
    assert set(seen) == {0, 1, 4, 5}  # ids that were not asked about are ignored


async def test_analyze_all_stops_when_the_provider_refuses():
    calls = []

    def handler(**_):
        calls.append(1)
        response = httpx.Response(401, request=httpx.Request("POST", "https://api.openai.com"))
        raise openai.AuthenticationError("bad key", response=response, body=None)

    settings = get_settings().model_copy(update={"ai_batch_size": 1, "ai_concurrency": 1})

    async def on_batch(_):
        pytest.fail("nothing was analysed")

    assert await AIMatcher(settings, _client(handler)).analyze_all(criteria(), [(i, facts()) for i in range(5)], on_batch) == "unavailable"
    assert len(calls) == 1


async def test_real_openai_client_sends_a_strict_schema(infra):
    """The real SDK over a mocked transport: checks the request we send and how the reply is read."""
    sent = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        sent.append(body)
        content = {"titles": ["API Developer"]} if body["response_format"]["json_schema"]["name"] == "AITitles" else {"jobs": [analysis(id=1).model_dump()]}
        return httpx2.Response(200, json={"id": "x", "object": "chat.completion", "created": 1, "model": "some-model", "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(content)}}]})

    settings = get_settings().model_copy(update={"openai_model": "some-model"})
    client = openai.AsyncOpenAI(api_key="sk-test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)))
    matcher = AIMatcher(settings, client)
    result = await matcher.analyze(criteria(), [(1, facts())])
    assert result[1].skills_score == 95
    assert await matcher.related_titles("Python Developer") == ["API Developer"]
    assert await matcher.related_titles("python developer") == ["API Developer"]  # from the cache
    await matcher.aclose()
    schema = sent[0]["response_format"]["json_schema"]
    assert len(sent) == 2 and sent[0]["model"] == "some-model"
    assert schema["strict"] is True and schema["schema"]["additionalProperties"] is False


@pytest.mark.parametrize(("wanted", "where", "score"), [
    ("kerala", "Kochi, India", 1), ("Kerala", "Thiruvananthapuram", 1), ("Kochi, Kerala", "Cochin", 1), ("Bangalore", "Bengaluru, India", 1),
    ("Kerala", "Bengaluru, India", 0.6), ("Kochi", "Trivandrum, India", 0.6), ("Kerala", "Berlin, Germany", 0),
])
def test_a_city_counts_as_its_state(wanted, where, score):
    assert component(rule_match(criteria(locations=[wanted]), facts(location=where, remote=False), WEIGHTS), "location").score == score

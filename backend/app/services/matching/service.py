"""Stores match results and decides which jobs need (re)analysis."""
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import session_scope
from app.models import Job, JobMatchResult, JobSkill
from app.schemas.search import SearchCriteria
from app.services.matching.ai import PROMPT_VERSION, AIMatcher, merge
from app.services.matching.rules import VERSION, JobFacts, MatchResult, rule_match
from app.utils.text import stable_hash


def input_hash(criteria: SearchCriteria, job_hash: str, settings: Settings) -> str:
    return stable_hash([VERSION, criteria.hash, job_hash, settings.weights])


async def load_facts(db: AsyncSession, job_ids: list[int]) -> dict[int, tuple[Job, JobFacts]]:
    if not job_ids:
        return {}
    jobs = (await db.execute(select(Job).where(Job.id.in_(job_ids)))).scalars().all()
    skills: dict[int, list[tuple[str, str]]] = {}
    for row in await db.execute(select(JobSkill.job_id, JobSkill.skill, JobSkill.requirement).where(JobSkill.job_id.in_(job_ids))):
        skills.setdefault(row.job_id, []).append((row.skill, row.requirement))
    return {j.id: (j, JobFacts.from_job(j, skills.get(j.id, []))) for j in jobs}


async def store(db: AsyncSession, profile_id: int, job_id: int, digest: str, result: MatchResult, settings: Settings, method: str, model: str | None = None) -> None:
    values = {
        "input_hash": digest, "score": result.score, "method": method, "model": model, "breakdown": result.breakdown(settings.weights),
        "matched_skills": result.matched_skills, "missing_skills": result.missing_skills, "explanation": result.explanation,
        "concerns": result.concerns, "recommended_action": result.recommended_action,
    }
    statement = insert(JobMatchResult).values(profile_id=profile_id, job_id=job_id, **values)
    await db.execute(statement.on_conflict_do_update(index_elements=["profile_id", "job_id"], set_=values))


async def match_with_rules(db: AsyncSession, profile_id: int, criteria: SearchCriteria, job_ids: list[int], settings: Settings, extra_titles: tuple[str, ...] = ()) -> None:
    """Score jobs whose stored result is missing or out of date. Current results, including AI ones, are kept."""
    existing = dict((await db.execute(select(JobMatchResult.job_id, JobMatchResult.input_hash).where(
        JobMatchResult.profile_id == profile_id, JobMatchResult.job_id.in_(job_ids)))).tuples().all())
    for job_id, (job, facts) in (await load_facts(db, job_ids)).items():
        digest = input_hash(criteria, job.content_hash, settings)
        if existing.get(job_id) != digest:
            await store(db, profile_id, job_id, digest, rule_match(criteria, facts, settings.weights, extra_titles), settings, "rules")


def ai_model_key(settings: Settings) -> str:
    return f"{settings.openai_model}#{PROMPT_VERSION}"[:80]


async def match_with_ai(matcher: AIMatcher, profile_id: int, criteria: SearchCriteria, job_ids: list[int], settings: Settings,
                        extra_titles: tuple[str, ...] = (), on_progress=None) -> tuple[str, int]:
    """Refine the best rule matches with AI. Returns (status, number analysed now or earlier)."""
    model = ai_model_key(settings)
    async with session_scope() as db:
        rows = (await db.execute(select(JobMatchResult).where(
            JobMatchResult.profile_id == profile_id, JobMatchResult.job_id.in_(job_ids), JobMatchResult.score >= settings.ai_min_rule_score,
        ).order_by(JobMatchResult.score.desc(), JobMatchResult.job_id).limit(settings.ai_max_jobs_per_search))).scalars().all()
        cached = sum(r.method == "ai" and r.model == model for r in rows)
        pending = [r.job_id for r in rows if not (r.method == "ai" and r.model == model)]
        facts = await load_facts(db, pending)
    if not pending:
        return "used" if cached else "not_needed", cached
    analysed = 0

    async def on_batch(analyses) -> None:
        nonlocal analysed
        async with session_scope() as db:
            for job_id, analysis in sorted(analyses.items()):
                job, fact = facts[job_id]
                result = merge(criteria, fact, rule_match(criteria, fact, settings.weights, extra_titles), analysis, settings.weights)
                await store(db, profile_id, job_id, input_hash(criteria, job.content_hash, settings), result, settings, "ai", model)
        analysed += len(analyses)
        if on_progress:
            await on_progress(cached + analysed)

    status = await matcher.analyze_all(criteria, [(i, facts[i][1]) for i in pending if i in facts], on_batch)
    if status == "unavailable" and cached:
        status = "partial"
    return status, cached + analysed

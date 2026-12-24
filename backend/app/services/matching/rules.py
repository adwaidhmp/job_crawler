"""Deterministic matching. Produces the score on its own, and the baseline that AI analysis refines."""
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.schemas.search import SearchCriteria
from app.utils.taxonomy import (
    SENIORITY_YEARS,
    annual_usd,
    canonical_skill,
    expand_skills,
    find_skills,
    in_area,
    mentions,
    parse_place,
    place_covers,
    role_relevance,
)

VERSION = "6"
UNKNOWN_VALUE = 0.5  # an unstated fact earns half its weight: neither a match nor a mismatch
MISMATCH_CAP = 55    # a stated deal-breaker keeps a job out of the "potential match" band
LOOSE_ROLE_CAP = 70  # a merely related role is never a "strong" match, however well the rest fits
LABELS = {"skills": "Skills", "experience": "Experience", "role": "Role relevance", "location": "Location",
          "employment": "Employment type", "other": "Salary, industry and education"}


@dataclass
class Component:
    key: str
    score: float | None  # 0-1, or None when the posting does not say
    detail: str

    @property
    def status(self) -> str:
        if self.score is None:
            return "unknown"
        return "match" if self.score >= 0.75 else "partial" if self.score >= 0.4 else "mismatch"


@dataclass
class JobFacts:
    """The parts of a job that matching reads. Built from a stored Job row."""

    title: str
    company: str
    description: str
    location: str | None
    countries: list[str]
    remote_scope: str | None
    work_mode: str | None
    employment_type: str | None
    seniority: str | None
    experience_min: float | None
    experience_max: float | None
    education: str | None
    category: str | None
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_period: str | None
    posted_at: datetime | None
    required: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)
    mentioned: list[str] = field(default_factory=list)

    @classmethod
    def from_job(cls, job, skills: list[tuple[str, str]]) -> "JobFacts":
        names = [f for f in cls.__dataclass_fields__ if f not in ("required", "preferred", "mentioned")]
        buckets = {"required": [], "preferred": [], "mentioned": []}
        for skill, requirement in sorted(skills):
            buckets[requirement].append(skill)
        return cls(**{n: getattr(job, n) for n in names}, **buckets)


@dataclass
class MatchResult:
    score: int
    components: list[Component]
    matched_skills: list[str]
    missing_skills: list[str]
    explanation: str
    concerns: list[str]
    recommended_action: str

    def breakdown(self, weights: dict[str, float]) -> list[dict]:
        total = sum(weights.values())
        return [{"key": c.key, "label": LABELS[c.key], "weight": round(100 * weights[c.key] / total, 1), "status": c.status,
                 "score": None if c.score is None else round(c.score * 100), "detail": c.detail} for c in self.components]


def _join(items: list[str], limit: int = 5) -> str:
    more = len(items) - limit
    return ", ".join(items[:limit]) + (f" and {more} more" if more > 0 else "")


def _years(low: float | None, high: float | None) -> str:
    fmt = lambda v: f"{v:g}"  # noqa: E731
    if high is None:
        return f"{fmt(low)}+ years"
    if not low:
        return f"up to {fmt(high)} year{'' if high == 1 else 's'}" if high else "no experience"
    return f"{fmt(low)} years" if low == high else f"{fmt(low)}–{fmt(high)} years"


def score_skills(criteria: SearchCriteria, job: JobFacts) -> tuple[Component, list[str], list[str]]:
    text = f"{job.title}\n{job.description}"
    listed = set(job.required) | set(job.preferred) | set(job.mentioned)
    have = expand_skills(criteria.skills)
    # Only what the posting names counts as matched. A skill it names that yours imply (SQL, from PostgreSQL) counts too.
    matched = [s for s in criteria.skills if s in listed or mentions(s, text)]
    matched += sorted(s for s in listed & have if s not in criteria.skills)
    must = job.required or job.mentioned
    missing = [s for s in must if s not in have]
    if not criteria.skills:
        wanted = set(find_skills(criteria.role))
        if wanted and wanted & listed:
            return Component("skills", 0.6, f"Mentions {_join(sorted(wanted & listed))} from your role. Add your skills for a precise match."), sorted(wanted & listed), []
        return Component("skills", None, "Add your skills to compare them with this job."), [], []
    if not listed and not matched:
        return Component("skills", None, "The posting does not name specific skills."), [], []
    nice = [s for s in job.preferred if s not in must]
    # Long wish lists are capped, so naming 20 tools does not sink an otherwise good fit.
    total = min(len(must) + 0.4 * len(nice), 8) or 1
    covered = sum(s in have for s in must) + 0.4 * sum(s in have for s in nice)
    direct = [s for s in matched if s not in listed]  # skills outside the dictionary that the text names
    coverage = min((covered + len(direct)) / total, 1.0)
    use = min(len(matched) / min(len(criteria.skills), 4), 1.0)
    score = round(0.65 * coverage + 0.35 * use, 3)
    detail = f"Matches {_join(matched)}." if matched else "None of your skills are mentioned."
    if missing:
        detail += f" Not in your profile: {_join(missing)}."
    return Component("skills", score, detail), matched, missing


def score_experience(criteria: SearchCriteria, job: JobFacts) -> Component:
    low, high = job.experience_min, job.experience_max
    stated = low is not None
    if not stated:
        if job.seniority not in SENIORITY_YEARS:
            return Component("experience", None, "The posting does not state the experience required.")
        low, high = SENIORITY_YEARS[job.seniority]
    mine_low, mine_high = criteria.years
    top = mine_high if mine_high is not None else 40.0
    if top < low:
        gap = low - top
        value = 0.6 if gap <= 1 else 0.3 if gap <= 2 else 0.05
    elif high is not None and mine_low > high:
        value = 0.6 if mine_low - high <= 2 else 0.35
    elif high is None and mine_low - low > 6:
        value = 0.7
    else:
        value = 1.0 if mine_low >= low else 0.85
    asked = _years(low, high)
    if stated:
        return Component("experience", value, f"Asks for {asked}; you have {_years(mine_low, mine_high)}.")
    # An inferred level is weaker evidence than a stated number.
    value = min(value, 0.85) if value >= 0.5 else max(value, 0.1)
    return Component("experience", value, f"No years stated. The title suggests a {job.seniority} level (typically {asked}).")


def score_location(criteria: SearchCriteria, job: JobFacts) -> Component:
    where = job.location or "an unstated location"
    if not criteria.locations:
        value, detail = 1.0, "You set no location preference."
    else:
        options = [_one_location(wanted, job) for wanted in criteria.locations]
        known = [o for o in options if o[0] is not None]
        best = max(known, key=lambda o: o[0]) if known else options[0]
        if best[0] is not None and best[0] < 0.5 and len(known) < len(options):
            best = next(o for o in options if o[0] is None)
        value, detail = best
    if criteria.work_modes and value is not None:
        if job.work_mode is None:
            detail += " The posting does not say whether it is remote, hybrid or on-site."
            value = min(value, 0.6)
        elif job.work_mode not in criteria.work_modes:
            value = min(value, 0.3)
            detail = f"This is {_mode(job.work_mode)}; you asked for {' or '.join(_mode(m) for m in criteria.work_modes)}. Location: {where}."
    return Component("location", value, detail)


def _mode(mode: str) -> str:
    return {"onsite": "on-site"}.get(mode, mode)


def _one_location(wanted: str, job: JobFacts) -> tuple[float | None, str]:
    where = job.location or "an unstated location"
    low = wanted.lower()
    if low == "worldwide":
        return 1.0, f"You accept any location; this job is in {where}." if job.location else "You accept any location."
    if low == "remote worldwide":
        if job.work_mode not in (None, "remote"):
            return 0.0, f"You want worldwide remote work; this is {_mode(job.work_mode)} in {where}."
        if job.remote_scope == "worldwide":
            return 1.0, "Remote and open worldwide."
        if job.countries:  # a job tied to named countries is not open worldwide, whatever else is unstated
            return 0.0, f"Limited to {where}; you want work that is open worldwide."
        if job.work_mode is None:
            return None, "The posting does not say whether it is remote."
        return None, "Remote, but the posting does not say from which countries."
    place = parse_place(wanted)
    country = next(iter(place.countries), None)
    if job.work_mode == "remote" and job.remote_scope == "worldwide":
        return 1.0, f"Remote and open worldwide, including {wanted}."
    text = (job.location or "").lower()
    if low in text or in_area(wanted, text):
        return 1.0, f"Located in {where}."
    if country and place_covers(job.countries, country):
        if job.work_mode == "remote" or country.lower() == low:
            return 1.0, f"Open to {country} ({where})."
        return 0.6, f"In {country}, but not in {wanted} ({where})."
    if job.countries:
        return 0.0, f"Limited to {where}; you asked for {wanted}."
    if job.location and not country and job.work_mode != "remote":
        return 0.0, f"In {where}; you asked for {wanted}."
    return None, f"The posting does not say whether {wanted} is possible" + (f" (it says “{job.location}”)." if job.location else ".")


def score_employment(criteria: SearchCriteria, job: JobFacts) -> Component:
    name = (job.employment_type or "").replace("_", "-")
    if not criteria.employment_types:
        return Component("employment", 1.0, "You set no employment preference.")
    if job.employment_type is None:
        return Component("employment", None, "The posting does not state the employment type.")
    ok = job.employment_type in criteria.employment_types
    return Component("employment", 1.0 if ok else 0.0, f"This is {name} work" + ("." if ok else "; you asked for something else."))


def score_other(criteria: SearchCriteria, job: JobFacts) -> Component:
    parts: list[float] = []
    notes: list[str] = []
    unknown: list[str] = []
    if criteria.expected_salary:
        wanted = annual_usd(criteria.expected_salary, criteria.salary_currency, "year")
        offered = annual_usd(job.salary_max or job.salary_min, job.salary_currency, job.salary_period)
        if offered is None:
            unknown.append("salary")
        else:
            parts.append(1.0 if offered >= wanted else 0.6 if offered >= 0.85 * wanted else 0.1)
            notes.append("Salary meets your expectation (approximate conversion)." if offered >= wanted else "Salary is below your expectation (approximate conversion).")
    if criteria.industries:
        text = f"{job.category or ''} {job.company} {job.description}".lower()
        hit = [i for i in criteria.industries if i.lower() in text]
        if hit:
            parts.append(1.0)
            notes.append(f"Mentions {_join(hit)}.")
        else:
            unknown.append("your preferred industries")
    if job.education:
        notes.append(f"Mentions education: {job.education}.")
        unknown.append("whether your education fits")
    if not parts and not unknown:
        return Component("other", 1.0, "No other requirements were found, and you set no salary or industry preference.")
    detail = " ".join(notes + ([f"Not known: {_join(unknown)}."] if unknown else []))
    return Component("other", (sum(parts) / len(parts)) if parts else None, detail)


def finalize(components: list[Component], weights: dict[str, float], matched: list[str], missing: list[str], explanation: str | None = None,
             extra_concerns: list[str] | None = None) -> MatchResult:
    """Weighted sum of the components, then caps for deal-breakers the posting states."""
    by_key = {c.key: c for c in components}
    total = sum(weights.values())
    score = 100 * sum(weights[c.key] * (UNKNOWN_VALUE if c.score is None else c.score) for c in components) / total
    blocked = [k for k in ("experience", "location") if by_key[k].score is not None and by_key[k].score < 0.25]
    if by_key["role"].score is not None and by_key["role"].score < 0.3:
        blocked.append("role")
    if blocked:
        score = min(score, MISMATCH_CAP)
    elif by_key["role"].score is not None and by_key["role"].score < 0.6:
        score = min(score, LOOSE_ROLE_CAP)
    score = int(round(max(0, min(score, 100))))
    concerns = [c.detail for c in components if c.status == "mismatch"]
    unknown = [LABELS[c.key].lower() for c in components if c.status == "unknown"]
    if unknown:
        concerns.append(f"Not stated or not comparable: {', '.join(unknown)}.")
    for concern in extra_concerns or []:
        if concern not in concerns:
            concerns.append(concern)
    if by_key["location"].status == "mismatch":
        action = "Skip unless your location preferences change"
    elif by_key["experience"].status == "mismatch":
        action = "Likely above or outside your experience level; check before applying"
    elif score >= 75:
        action = "Review the posting and apply" if not unknown else "Confirm the unstated details, then apply"
    elif score >= 60:
        action = "Worth a closer look"
    else:
        action = "Low priority"
    return MatchResult(score, components, matched, missing, explanation or _explain(by_key), concerns[:8], action)


def _explain(by_key: dict[str, Component]) -> str:
    good = [k for k in ("role", "skills", "experience", "location") if by_key[k].status == "match"]
    words = {"role": "the role", "skills": "your skills", "experience": "your experience", "location": "your location"}
    start = f"Fits {_and([words[k] for k in good])}. " if good else ""
    rest = [by_key[k].detail for k in ("skills", "experience") if by_key[k].status != "unknown"]
    return (start + " ".join(rest)).strip() or "The posting gives too little detail for a firm assessment."


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def rule_match(criteria: SearchCriteria, job: JobFacts, weights: dict[str, float], extra_titles: tuple[str, ...] = ()) -> MatchResult:
    skills, matched, missing = score_skills(criteria, job)
    relevance = role_relevance(criteria.role, job.title, set(criteria.skills), extra_titles)
    closeness = "Close to" if relevance >= 0.75 else "Related to" if relevance >= 0.4 else "Different from"
    role = Component("role", relevance, f"{closeness} “{criteria.role}”.")
    return finalize([skills, score_experience(criteria, job), role, score_location(criteria, job), score_employment(criteria, job), score_other(criteria, job)],
                    weights, matched, missing)


def is_candidate(criteria: SearchCriteria, title: str, location: str | None, remote: bool | None, extra_titles: tuple[str, ...] = ()) -> bool:
    """Cheap test on a bare listing: is the role related, and is the location not plainly ruled out?"""
    if role_relevance(criteria.role, title, set(criteria.skills), extra_titles) < 0.45:
        return False
    if not criteria.locations:
        return True
    place = parse_place(location)
    probe = JobFacts(title=title, company="", description="", location=location, countries=list(place.countries),
                     remote_scope=("worldwide" if place.worldwide else "restricted" if place.countries else None) if remote else None,
                     work_mode="remote" if remote else "onsite" if remote is False else None, employment_type=None, seniority=None, experience_min=None, experience_max=None, education=None,
                     category=None, salary_min=None, salary_max=None, salary_currency=None, salary_period=None, posted_at=None)
    return any((value := _one_location(wanted, probe)[0]) is None or value > 0 for wanted in criteria.locations)


def too_old(criteria: SearchCriteria, posted_at: datetime | None) -> bool:
    """Only a known date can rule a job out."""
    return bool(criteria.posted_within_days and posted_at and (datetime.now(UTC) - posted_at).days > criteria.posted_within_days)


__all__ = ["Component", "JobFacts", "MatchResult", "canonical_skill", "finalize", "is_candidate", "rule_match", "too_old"]

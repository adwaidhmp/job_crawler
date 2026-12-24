from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.utils.taxonomy import USD_RATES, canonical_skill
from app.utils.text import stable_hash

ExperienceLevel = Literal["fresher", "0-1", "1-2", "2-3", "3-5", "5-8", "8+"]
EXPERIENCE_YEARS: dict[str, tuple[float, float | None]] = {
    "fresher": (0, 0), "0-1": (0, 1), "1-2": (1, 2), "2-3": (2, 3), "3-5": (3, 5), "5-8": (5, 8), "8+": (8, None)}
WorkMode = Literal["remote", "hybrid", "onsite"]
EmploymentType = Literal["full_time", "part_time", "contract", "internship", "temporary"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Medium = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


def experience_level(low: float, high: float | None) -> str:
    return next((k for k, v in EXPERIENCE_YEARS.items() if v == (low, high)), "8+")


class SearchCriteria(BaseModel):
    role: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    experience: ExperienceLevel
    skills: list[Short] = Field(default=[], max_length=40)
    locations: list[Medium] = Field(default=[], max_length=10)
    work_modes: list[WorkMode] = []
    employment_types: list[EmploymentType] = []
    expected_salary: int | None = Field(None, gt=0, le=2_000_000_000, description="Per year, in salary_currency")
    salary_currency: str = "INR"
    posted_within_days: int | None = Field(None, ge=1, le=365)
    industries: list[Medium] = Field(default=[], max_length=10)
    excluded_companies: list[Medium] = Field(default=[], max_length=50)

    @field_validator("role")
    @classmethod
    def _has_letters(cls, value: str) -> str:
        if not any(ch.isalpha() for ch in value):
            raise ValueError("Enter a job role, for example “Python Backend Developer”")
        return " ".join(value.split())

    @field_validator("skills")
    @classmethod
    def _canonical(cls, value: list[str]) -> list[str]:
        return list({s.lower(): s for s in map(canonical_skill, value)}.values())

    @field_validator("locations", "industries", "excluded_companies", "work_modes", "employment_types")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        return list({v.lower(): v for v in value}.values())

    @field_validator("salary_currency")
    @classmethod
    def _currency(cls, value: str) -> str:
        if value.upper() not in USD_RATES:
            raise ValueError("Unsupported currency")
        return value.upper()

    @property
    def years(self) -> tuple[float, float | None]:
        return EXPERIENCE_YEARS[self.experience]

    @property
    def hash(self) -> str:
        data = self.model_dump()
        for key, value in data.items():
            if isinstance(value, list):
                data[key] = sorted(v.lower() for v in value)
        data["role"] = data["role"].lower()
        return stable_hash(data)

    @classmethod
    def from_profile(cls, profile) -> "SearchCriteria":
        fields = {k: getattr(profile, k) for k in cls.model_fields if k != "experience"}
        return cls(experience=experience_level(profile.experience_min, profile.experience_max), **fields)

    def profile_columns(self) -> dict:
        low, high = self.years
        return self.model_dump(exclude={"experience"}) | {"experience_min": low, "experience_max": high, "criteria_hash": self.hash}

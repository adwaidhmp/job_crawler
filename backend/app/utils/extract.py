"""Facts read out of a job description with rules. Anything not stated is returned as None, never guessed."""
import re
from dataclasses import dataclass, field

from app.utils.taxonomy import find_skills

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_NUM = r"(\d{1,2}(?:\.\d)?|" + "|".join(_WORDS) + r")"
_RANGE = re.compile(_NUM + r"\s*\+?\s*(?:-|–|—|to)\s*" + _NUM + r"\s*\+?\s*(?:years?|yrs?)\b", re.I)
_SINGLE = re.compile(_NUM + r"\s*(\+|plus|or more)?\s*(?:\(\d+\)\s*)?\+?\s*(?:years?|yrs?)\b", re.I)
_EXPERIENCE = re.compile(r"experience|exp\b|background|track record|working (?:with|in|as|on)|hands-on|building|developing|professional|industry", re.I)
_NOT_CANDIDATE = re.compile(r"\b(we have|our (?:company|team|founders?|clients?)|founded|for over|for more than|over the (?:past|last)|vesting|"
                            r"contract|sabbatical|anniversary|years old|years ago|of age|tenure|history|combined|we've|per year|warranty|"
                            r"next|last|past)\b", re.I)
_FRESHER = re.compile(r"\b(freshers?|no (?:prior |previous )?(?:work )?experience (?:required|needed|necessary)|recent graduates?|new grads?)\b", re.I)


def _number(value: str) -> float:
    return float(_WORDS.get(value.lower(), 0) or value)


def experience_range(text: str) -> tuple[float | None, float | None]:
    """Years required. When several are listed, the highest stated minimum wins (usually the overall requirement)."""
    best: tuple[float, float | None] | None = None
    for line in re.split(r"\n|(?<=[.;!?])\s+(?=[A-Z•])", text):
        if not _EXPERIENCE.search(line):
            continue
        spans = []
        for match in _RANGE.finditer(line):
            low, high = _number(match.group(1)), _number(match.group(2))
            if low <= high <= 25:
                spans.append((match.start(), match.end(), low, high))
        for match in _SINGLE.finditer(line):
            if not any(s <= match.start() < e for s, e, *_ in spans):
                spans.append((match.start(), match.end(), _number(match.group(1)), None))
        for start, end, low, high in spans:
            around = line[max(0, start - 45):end + 25]
            if low > 20 or _NOT_CANDIDATE.search(around):
                continue
            if best is None or low > best[0]:
                best = (low, high)
    if best:
        return best
    return (0.0, 1.0) if _FRESHER.search(text) else (None, None)


_PREFERRED = re.compile(r"nice[- ]to[- ]have|preferred|bonus|\bplus\b|good to have|desirable|desired|would be (?:great|nice|an advantage)|"
                        r"advantageous|ideally|brownie|extra credit|optional", re.I)
_REQUIRED = re.compile(r"requirement|qualification|must[- ]have|what you(?:'|’)?(?:ll)? (?:need|bring|have)|who you are|you have|"
                       r"skills|about you|looking for|your profile|minimum|required|mandatory|essential", re.I)


@dataclass
class SkillSets:
    required: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)
    mentioned: list[str] = field(default_factory=list)


def _is_heading(line: str) -> bool:
    return len(line) <= 70 and not line.startswith("• ") and (line.endswith(":") or not re.search(r"[.!?,;]$", line))


def split_skills(title: str, description: str, tags: list[str] | None = None) -> SkillSets:
    """Classify skills by the section or line that mentions them."""
    required, preferred, mentioned = {}, {}, dict.fromkeys(find_skills(title))
    section = "mentioned"
    for line in description.split("\n"):
        line = line.strip()
        if not line:
            continue
        if _is_heading(line):
            section = "preferred" if _PREFERRED.search(line) else "required" if _REQUIRED.search(line) else "mentioned"
        target = "preferred" if _PREFERRED.search(line) else section
        bucket = {"required": required, "preferred": preferred, "mentioned": mentioned}[target]
        for skill in find_skills(line):
            bucket[skill] = None
    for tag in tags or []:
        for skill in find_skills(tag):
            mentioned[skill] = None
    return SkillSets(
        list(required),
        [s for s in preferred if s not in required],
        [s for s in mentioned if s not in required and s not in preferred],
    )


_EDUCATION = (
    (re.compile(r"\bph\.?d\b|doctorate", re.I), "PhD"),
    (re.compile(r"\bmaster(?:'|’)?s?\b(?: degree| of| in)|\bm\.?tech\b|\bm\.?sc\b|\bmba\b|\bMCA\b", re.I), "Master's degree"),
    (re.compile(r"(?i:\bbachelor|\bb\.?tech\b|\bb\.?sc\b)|\bB\.?E\.?\b(?=[ ,/])|\bBCA\b|(?i:\b(?:cs|computer science|college|university|engineering) degree|degree in\b)"), "Bachelor's degree"),
)


def education_requirement(text: str) -> str | None:
    """The lowest degree mentioned, with a note when the posting accepts equivalent experience."""
    lowest = next((label for pattern, label in reversed(_EDUCATION) if pattern.search(text)), None)
    if lowest and re.search(r"equivalent (?:\w+ ){0,3}experience|or equivalent", text, re.I):
        return f"{lowest} or equivalent experience"
    return lowest


_EMPLOYMENT = (
    ("internship", re.compile(r"intern(ship)?\b|working student|werkstudent|student|stage\b|trainee", re.I)),
    ("temporary", re.compile(r"temporary|temp\b|tijdelijk|seasonal", re.I)),
    ("contract", re.compile(r"contract(or)?\b(?!.*permanent)|freelanc|selbst|consultant basis", re.I)),
    ("part_time", re.compile(r"part[- _]?time|parttime|minijob|teilzeit", re.I)),
    ("full_time", re.compile(r"full[- _]?time|fulltime|permanent|unbefristet|vollzeit|cdi\b|vast dienstverband|regular", re.I)),
)


def employment_type(*values: str | None) -> str | None:
    text = " ; ".join(v for v in values if v)
    if re.search(r"unbefristet|onbepaalde|indefinite contract|permanent contract", text, re.I):
        return "full_time" if not re.search(r"part[- ]?time", text, re.I) else "part_time"
    return next((name for name, pattern in _EMPLOYMENT if pattern.search(text)), None)


def work_mode(*values: str | None) -> str | None:
    text = " ; ".join(v for v in values if v)
    if re.search(r"\bhybrid\b", text, re.I):
        return "hybrid"
    if re.search(r"\bremote\b|work from home|home[- ]based|\bwfh\b", text, re.I):
        return "remote"
    if re.search(r"\bon-?\s?site\b|\bin-?\s?office\b", text, re.I):
        return "onsite"
    return None

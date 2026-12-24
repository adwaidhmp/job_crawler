"""Deterministic knowledge used before (and without) AI: skills, role families and places."""
import re
from dataclasses import dataclass, field
from functools import lru_cache

from app.utils.skill_catalog import CAPITAL_ONLY, EXTRA_ALIASES, SKILL_GROUPS

# --- Skills -----------------------------------------------------------------------------------------
# canonical name -> aliases (matched case-insensitively as whole words)
SKILLS: dict[str, tuple[str, ...]] = {
    "Python": (), "Django": (), "FastAPI": ("fast api",), "Flask": (), "SQLAlchemy": (), "Celery": (),
    "Pandas": (), "NumPy": (), "PyTorch": (), "TensorFlow": (), "scikit-learn": ("sklearn", "scikit learn"),
    "Java": (), "Spring Boot": ("springboot", "spring framework"), "Hibernate": (), "Kotlin": (), "Scala": (),
    "JavaScript": ("java script", "ecmascript"), "TypeScript": (), "Node.js": ("nodejs", "node js"),
    "Express": ("express.js", "expressjs"), "NestJS": ("nest.js",), "React": ("react.js", "reactjs"),
    "React Native": (), "Next.js": ("nextjs",), "Vue.js": ("vue", "vuejs"), "Angular": ("angularjs",),
    "Svelte": (), "Redux": (), "HTML": ("html5",), "CSS": ("css3",), "Tailwind CSS": ("tailwind",),
    "PHP": (), "Laravel": (), "Symfony": (), "WordPress": (), "Ruby": (), "Ruby on Rails": ("rails", "ror"),
    "C++": (), "C#": (), ".NET": ("dotnet", ".net core", "asp.net"), "Rust": (), "Elixir": (),
    "Swift": (), "SwiftUI": (), "Objective-C": (), "Flutter": (), "Dart": (), "Android": (), "iOS": (),
    "SQL": (), "PostgreSQL": ("postgres",), "MySQL": (), "SQL Server": ("mssql",), "Oracle": (), "MongoDB": ("mongo",),
    "Redis": (), "Elasticsearch": ("elastic search", "opensearch"), "Cassandra": (), "DynamoDB": (),
    "Snowflake": (), "BigQuery": (), "Redshift": (), "ClickHouse": (), "NoSQL": (),
    "REST APIs": ("rest api", "restful", "rest", "restful apis", "restful api"), "GraphQL": (), "gRPC": (),
    "Microservices": ("microservice", "micro-services"), "WebSockets": ("websocket",),
    "Docker": (), "Kubernetes": ("k8s",), "Terraform": (), "Ansible": (), "Helm": (), "Jenkins": (),
    "GitHub Actions": (), "GitLab CI": (), "CI/CD": ("ci cd", "cicd", "continuous integration"),
    "AWS": ("amazon web services",), "Azure": (), "Google Cloud": ("gcp", "google cloud platform"),
    "Linux": (), "Git": (), "Bash": ("shell scripting",), "Nginx": (), "Prometheus": (), "Grafana": (),
    "Kafka": ("apache kafka",), "RabbitMQ": (), "Airflow": ("apache airflow",), "Spark": ("apache spark", "pyspark"),
    "Hadoop": (), "dbt": (), "Databricks": (), "ETL": ("elt",), "Tableau": (), "Power BI": ("powerbi",), "Looker": (),
    "Excel": (), "Machine Learning": ("ml",), "Deep Learning": (), "NLP": ("natural language processing",),
    "Computer Vision": (), "LLMs": ("llm", "large language models"), "LangChain": (), "RAG": (), "MLOps": (),
    "Statistics": (), "A/B Testing": ("ab testing",), "Selenium": (), "Cypress": (), "Playwright": (),
    "Pytest": (), "Jest": (), "Unit Testing": ("unit tests",), "Test Automation": ("automation testing",),
    "Figma": (), "Sketch": (), "Adobe XD": (), "Photoshop": (), "Illustrator": (), "Wireframing": ("wireframes",),
    "Prototyping": (), "User Research": (), "Design Systems": ("design system",), "Usability Testing": (),
    "Agile": (), "Scrum": (), "Jira": (), "Product Strategy": (), "Roadmapping": ("product roadmap",),
    "SEO": (), "SEM": (), "Google Analytics": (), "Google Ads": (), "Content Marketing": (), "Copywriting": (),
    "Email Marketing": (), "Social Media": (), "HubSpot": (), "Salesforce": (), "CRM": (),
    "Lead Generation": (), "Cold Calling": (), "Negotiation": (), "Account Management": (),
    "Accounting": (), "Financial Modeling": ("financial modelling",), "GAAP": (), "SAP": (), "QuickBooks": (), "Tally": (),
    "Recruiting": ("talent acquisition",), "Payroll": (), "Zendesk": (), "Customer Support": (),
    "Penetration Testing": ("pentesting",), "SIEM": (), "OWASP": (), "Networking": (),
}
# Ambiguous words that need context, so prose such as "go to market" is not read as a skill.
_SPECIAL = {
    "Go": re.compile(r"\b[Gg]olang\b|(?<![\w-])Go(?=\s*(?:[,/);]|\band\b|\bor\b|developer|engineer|programming|language|microservices))"),
    "R": re.compile(r"(?<![\w&])R(?=\s*(?:[,/)]|programming\b|language\b))(?!/?&)"),
    "C": re.compile(r"(?<![\w.])C(?=\s*(?:/\s*C\+\+|programming\b|language\b))"),
}
# Having the first skill is evidence for the others.
IMPLIES = {
    "Django": ("Python",), "FastAPI": ("Python", "REST APIs"), "Flask": ("Python",), "SQLAlchemy": ("Python", "SQL"),
    "Pandas": ("Python",), "PyTorch": ("Python",), "PostgreSQL": ("SQL",), "MySQL": ("SQL",), "SQL Server": ("SQL",),
    "React": ("JavaScript",), "Next.js": ("React", "JavaScript"), "Vue.js": ("JavaScript",), "Angular": ("TypeScript", "JavaScript"),
    "TypeScript": ("JavaScript",), "Node.js": ("JavaScript",), "NestJS": ("Node.js", "TypeScript", "JavaScript"),
    "Express": ("Node.js", "JavaScript"), "Spring Boot": ("Java",), "Laravel": ("PHP",), "Ruby on Rails": ("Ruby",),
    "Flutter": ("Dart",), "MongoDB": ("NoSQL",), "DynamoDB": ("NoSQL", "AWS"), "GitHub Actions": ("CI/CD",),
    "GitLab CI": ("CI/CD",), "Jenkins": ("CI/CD",), "Tailwind CSS": ("CSS",),
}
LANGUAGE_SKILLS = {
    "Python", "Java", "JavaScript", "TypeScript", "Node.js", "PHP", "Ruby", "Ruby on Rails", "C++", "C#", ".NET",
    "Go", "Rust", "Kotlin", "Scala", "Swift", "Elixir", "React", "Angular", "Vue.js", "Flutter", "React Native",
}


def _word(term: str) -> str:
    return rf"(?<![A-Za-z0-9+#.]){re.escape(term)}(?![A-Za-z0-9+#]|\.[A-Za-z])"


_ALIASES = {name.lower(): name for name in SKILLS} | {a.lower(): n for n, al in SKILLS.items() for a in al}
_ALIASES |= {"go": "Go", "golang": "Go", "r": "R", "c": "C"}
_COMBINED = re.compile("|".join(
    _word(a) for a in sorted((a for a in _ALIASES if a not in ("go", "golang", "r", "c")), key=len, reverse=True)), re.I)


# Ordinary English words in lower case ("excel at", "the rest"), product names when capitalised.
_NEEDS_CAPITAL = {"rest", "excel", "express", "spark", "rust", "swift", "sketch", "oracle", "helm", "flask", "dart", "rails",
                  "bash", "ruby", "illustrator", "negotiation", "networking", "statistics", "looker", "tally", "elt", "rag"} | CAPITAL_ONLY
# Every spelling that stands for a skill, including those only offered in the search form.
_PICKABLE = {name: EXTRA_ALIASES.get(name, ()) for names in SKILL_GROUPS.values() for name in names if name not in SKILLS and name not in _SPECIAL}
_KNOWN = {n.lower(): n for n in _PICKABLE} | {a: n for n, aliases in _PICKABLE.items() for a in aliases} | _ALIASES


def canonical_skill(value: str) -> str:
    clean = re.sub(r"\s+", " ", value).strip()
    return _KNOWN.get(clean.lower(), clean)


def find_skills(text: str) -> list[str]:
    found = dict.fromkeys(
        _ALIASES[m.group(0).lower()] for m in _COMBINED.finditer(text)
        if m.group(0).lower() not in _NEEDS_CAPITAL or m.group(0)[0].isupper())
    for name, pattern in _SPECIAL.items():
        if pattern.search(text):
            found[name] = None
    return list(found)


def mentions(term: str, text: str) -> bool:
    """Whole-word mention of a skill someone asked for, in any of its spellings."""
    if term in _SPECIAL:
        return bool(_SPECIAL[term].search(text))
    return any(m.group(0).lower() not in _NEEDS_CAPITAL or m.group(0)[0].isupper() for m in _spellings(term).finditer(text))


@lru_cache(maxsize=1024)
def _spellings(term: str) -> re.Pattern[str]:
    names = {term.lower(), *SKILLS.get(term, ()), *_PICKABLE.get(term, ())}
    return re.compile("|".join(map(_word, sorted(names, key=len, reverse=True))), re.I)


def skill_catalog() -> list[dict]:
    """The skills to choose from, with other spellings so that a search for “golang” finds Go."""
    also = {"Go": ("golang",)}
    return [{"name": group, "skills": [{"name": n, "aliases": list(SKILLS.get(n) or _PICKABLE.get(n) or also.get(n, ()))} for n in names]}
            for group, names in SKILL_GROUPS.items()]


def expand_skills(skills: list[str]) -> set[str]:
    result = {canonical_skill(s) for s in skills}
    for skill in list(result):
        result.update(IMPLIES.get(skill, ()))
    return result


# --- Roles ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class RoleFamily:
    key: str
    pattern: re.Pattern
    titles: tuple[str, ...]
    related: dict[str, float] = field(default_factory=dict)


def _f(key, pattern, titles, **related):
    return RoleFamily(key, re.compile(pattern, re.I), titles, related)


# Order matters: the first pattern that matches a title decides its family.
FAMILIES: tuple[RoleFamily, ...] = (
    _f("engineering_manager", r"(engineering|software( development)?) (manager|director|head)|head of engineering|\bcto\b",
       ("Engineering Manager",), software=0.3, backend=0.25),
    _f("technical_writer", r"technical writer|documentation", ("Technical Writer", "Documentation Specialist"), content=0.6),
    _f("sales_engineer", r"(sales|solutions?|pre.?sales|customer|partner|field|support|forward deployed) (engineer|architect|consultant)",
       ("Solutions Engineer", "Sales Engineer"), software=0.4, sales=0.4, support=0.5),
    _f("ml", r"machine learning|\bml\b|\b(ai|genai)\b.*(engineer|developer|scientist|research|architect)|(engineer|developer|scientist).*\bai\b|deep learning|\bnlp\b|computer vision|\bllm",
       ("Machine Learning Engineer", "AI Engineer", "ML Engineer", "Applied Scientist"),
       data_science=0.7, data_engineering=0.5, backend=0.4, software=0.5),
    _f("data_engineering", r"data (platform )?engineer|\betl\b|analytics engineer|big data|data warehouse",
       ("Data Engineer", "Analytics Engineer", "ETL Developer"), data_analysis=0.45, backend=0.5, ml=0.5, software=0.5, data_science=0.5),
    _f("data_science", r"data scien|statistician|quantitative", ("Data Scientist", "Applied Scientist"),
       ml=0.75, data_analysis=0.6, data_engineering=0.5),
    _f("data_analysis", r"(data|business intelligence|\bbi\b|product|marketing) analy(st|tics)|\bbi\b developer",
       ("Data Analyst", "BI Analyst", "Business Intelligence Analyst"), data_science=0.5, data_engineering=0.45, business_analysis=0.6),
    _f("mobile", r"android|\bios\b|mobile|flutter|react native", ("Mobile Developer", "Android Developer", "iOS Developer", "Flutter Developer"),
       frontend=0.4, software=0.5, fullstack=0.4),
    _f("qa", r"\bqa\b|quality assurance|\bsdet\b|test (automation |engineer)|\btester\b|quality engineer|in test\b",
       ("QA Engineer", "SDET", "Test Automation Engineer"), software=0.4),
    _f("security", r"security|penetration|\bsoc\b|appsec", ("Security Engineer", "Security Analyst"), devops=0.4),
    _f("devops", r"devops|\bsre\b|site reliability|platform engineer|cloud (engineer|architect)|infrastructure|systems? (engineer|administrator)|kubernetes",
       ("DevOps Engineer", "Site Reliability Engineer", "Cloud Engineer", "Platform Engineer"), backend=0.45, software=0.45, security=0.4),
    _f("fullstack", r"full.?stack", ("Full Stack Developer", "Full Stack Engineer", "Software Engineer", "Web Developer"),
       backend=0.75, frontend=0.75, software=0.85),
    _f("frontend", r"front.?end|\bui (developer|engineer)|\breact\b|angular|\bvue\b|web developer",
       ("Frontend Developer", "Frontend Engineer", "UI Developer", "React Developer", "Web Developer"),
       fullstack=0.75, software=0.65, mobile=0.4, design=0.25),
    _f("backend", r"back.?end|\bapi (developer|engineer)|server.?side|(python|django|fastapi|java|golang|\bgo\b|node(\.js)?|php|laravel|ruby|rails|\.net|c#|rust|scala|kotlin) (software )?(developer|engineer|programmer)",
       ("Backend Developer", "Backend Engineer", "Software Engineer", "API Developer", "Associate Backend Engineer", "Junior Software Engineer"),
       fullstack=0.8, software=0.85, data_engineering=0.45, devops=0.4, ml=0.4),
    _f("software", r"software|developer|programmer|\bsde\b|\bswe\b|member of technical staff|application engineer|product engineer",
       ("Software Engineer", "Software Developer", "Application Developer", "SDE"),
       backend=0.85, fullstack=0.85, frontend=0.7, mobile=0.55, devops=0.45, data_engineering=0.5, ml=0.5, qa=0.4),
    _f("design", r"designer|\bux\b|user experience|design lead", ("Product Designer", "UX Designer", "UI/UX Designer"), frontend=0.25),
    _f("product_manager", r"product (manager|owner|lead)", ("Product Manager", "Product Owner", "Associate Product Manager"),
       project_manager=0.5, business_analysis=0.45),
    _f("project_manager", r"(project|program|programme|delivery) (manager|lead|coordinator)|scrum master",
       ("Project Manager", "Program Manager", "Scrum Master"), product_manager=0.45, operations=0.4),
    _f("business_analysis", r"business analyst|business analysis", ("Business Analyst",), data_analysis=0.6, product_manager=0.4),
    _f("content", r"content|copywriter|editor|writer|journalist", ("Content Writer", "Copywriter", "Content Strategist"), marketing=0.55, technical_writer=0.5),
    _f("marketing", r"marketing|\bseo\b|growth|brand|social media|demand gen", ("Marketing Manager", "Digital Marketing Specialist", "Growth Marketer"),
       content=0.5, sales=0.3),
    _f("customer_success", r"customer success", ("Customer Success Manager",), support=0.6, sales=0.45),
    _f("support", r"(customer|technical|product|it) (support|service|care)|help.?desk|support (specialist|agent|representative)",
       ("Customer Support Specialist", "Technical Support Engineer"), customer_success=0.6),
    _f("sales", r"sales|account (executive|manager)|business development|\bsdr\b|\bbdr\b", ("Account Executive", "Sales Development Representative", "Business Development Manager"),
       customer_success=0.45, marketing=0.3),
    _f("hr", r"recruit|talent|human resources|\bhr\b|people (partner|operations)", ("Recruiter", "HR Manager", "Talent Acquisition Specialist"), operations=0.3),
    _f("finance", r"financ|accountant|accounting|controller|bookkeep|audit|\btax\b", ("Accountant", "Financial Analyst", "Finance Manager"), operations=0.3),
    _f("legal", r"legal|counsel|lawyer|paralegal|compliance", ("Legal Counsel", "Compliance Officer"), ),
    _f("operations", r"operations|\bops\b|supply chain|logistics", ("Operations Manager", "Operations Associate"), project_manager=0.45),
)
FAMILY_BY_KEY = {f.key: f for f in FAMILIES}

SENIORITY = (
    ("intern", re.compile(r"\bintern(ship)?\b|\btrainee\b|working student|werkstudent|apprentice", re.I), (0, 1)),
    ("executive", re.compile(r"\b(chief|cto|ceo|cfo|vp|vice president|director|head of)\b", re.I), (10, None)),
    ("lead", re.compile(r"\b(lead|principal|staff|architect)\b(?! generation)|technical staff lead", re.I), (7, None)),
    ("senior", re.compile(r"\b(senior|sr)\b", re.I), (5, None)),
    ("junior", re.compile(r"\b(junior|jr|associate|entry[- ]level|graduate|fresher|new grad)\b", re.I), (0, 2)),
    ("mid", re.compile(r"\b(mid[- ]?level|mid|intermediate)\b", re.I), (2, 5)),
)
SENIORITY_YEARS = {name: years for name, _, years in SENIORITY}


def seniority_of(title: str) -> str | None:
    if re.search(r"member of (the )?technical staff", title, re.I):
        return "senior" if re.search(r"\bsenior\b", title, re.I) else None
    return next((name for name, pattern, _ in SENIORITY if pattern.search(title)), None)


def role_family(title: str) -> str | None:
    return next((f.key for f in FAMILIES if f.pattern.search(title)), None)


_GENERIC = {"engineer", "developer", "manager", "specialist", "associate", "senior", "junior", "lead", "staff", "principal",
            "intern", "remote", "hybrid", "the", "of", "and", "for", "in", "a", "i", "ii", "iii", "iv", "mid", "level", "sr", "jr",
            "team", "head", "director", "analyst", "consultant", "executive", "officer", "assistant", "coordinator"}


def role_tokens(title: str) -> set[str]:
    text = re.sub(r"[^a-z0-9+#. ]+", " ", re.sub(r"\b(back|front|full)[- ](end|stack)\b", r"\1\2", title.lower()))
    return {t.strip(".") for t in text.split() if t.strip(".") and t.strip(".") not in _GENERIC}


@lru_cache(maxsize=4096)
def _role_parts(title: str) -> tuple[str | None, frozenset[str], frozenset[str]]:
    return role_family(title), frozenset(role_tokens(title)), frozenset(find_skills(title))


def role_relevance(wanted: str, title: str, skills: set[str] | None = None, extra_titles: tuple[str, ...] = ()) -> float:
    """0-1 similarity of a job title to the wanted role, with no AI involved."""
    want_family, want_tokens, want_tech = _role_parts(wanted)
    family, tokens, tech = _role_parts(title)
    overlap = len(want_tokens & tokens) / len(want_tokens) if want_tokens else 0.0
    if want_family and family:
        if want_family == family:
            score = 0.85 + 0.15 * overlap
        else:
            score = max(FAMILY_BY_KEY[want_family].related.get(family, 0.0), 0.5 * overlap)
    else:
        score = overlap * (0.95 if not want_family else 0.6)
    for extra in extra_titles:
        extra_tokens = role_tokens(extra)
        if extra_tokens and extra_tokens <= tokens:
            score = max(score, 0.8)
    # "Java Backend Engineer" is a weaker fit for someone who asked for Python and does not list Java.
    known = {canonical_skill(s) for s in (skills or set())} | want_tech
    title_languages = tech & LANGUAGE_SKILLS
    if title_languages and known & LANGUAGE_SKILLS and not title_languages & known:
        score *= 0.6
    return round(min(score, 1.0), 3)


def related_titles(role: str) -> list[str]:
    family = role_family(role)
    titles = [role]
    if family:
        titles += FAMILY_BY_KEY[family].titles
        tech = next((s for s in find_skills(role) if s in LANGUAGE_SKILLS), None)
        if tech and family in ("backend", "frontend", "fullstack", "software"):
            titles[1:1] = [f"{tech} Developer", f"{tech} Software Engineer"]
    seen: dict[str, str] = {}
    for title in titles:
        seen.setdefault(title.lower(), title)
    return list(seen.values())


# --- Places -----------------------------------------------------------------------------------------
COUNTRIES: dict[str, tuple[str, ...]] = {
    "India": ("bharat", "bangalore", "bengaluru", "mumbai", "delhi", "new delhi", "ncr", "hyderabad", "pune", "chennai", "gurugram",
              "gurgaon", "noida", "kolkata", "ahmedabad", "kochi", "cochin", "trivandrum", "thiruvananthapuram", "jaipur", "indore",
              "coimbatore", "chandigarh", "karnataka", "maharashtra", "tamil nadu", "telangana", "kerala", "uttar pradesh", "haryana",
              "gujarat", "west bengal", "calicut", "kozhikode", "mysore", "mysuru", "nagpur", "lucknow", "ernakulam", "thrissur", "kollam",
              "kannur", "kottayam", "palakkad", "malappuram", "alappuzha"),
    "United States": ("usa", "u.s.", "u.s.a.", "us", "united states of america", "san francisco", "new york", "nyc", "seattle", "austin", "boston",
                      "chicago", "los angeles", "denver", "atlanta", "california", "texas", "washington", "palo alto", "mountain view",
                      "san jose", "santa clara", "miami", "dallas", "houston", "philadelphia", "phoenix", "san diego", "sf", "bay area"),
    "Canada": ("toronto", "vancouver", "montreal", "ottawa", "calgary", "waterloo", "ontario", "british columbia"),
    "United Kingdom": ("uk", "u.k.", "england", "scotland", "london", "manchester", "edinburgh", "bristol", "great britain"),
    "Ireland": ("dublin", "cork"), "Germany": ("deutschland", "berlin", "munich", "münchen", "hamburg", "cologne", "köln", "frankfurt",
              "stuttgart", "düsseldorf", "dusseldorf", "leipzig", "nuremberg", "hannover", "dresden", "bonn"),
    "France": ("paris", "lyon", "toulouse", "marseille", "bordeaux", "nantes"), "Spain": ("madrid", "barcelona", "valencia", "malaga"),
    "Portugal": ("lisbon", "porto"), "Netherlands": ("amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague"),
    "Belgium": ("brussels", "antwerp"), "Switzerland": ("zurich", "zürich", "geneva", "basel"), "Austria": ("vienna", "wien"),
    "Italy": ("milan", "rome", "turin"), "Poland": ("warsaw", "krakow", "wroclaw", "gdansk"), "Romania": ("bucharest", "cluj"),
    "Czech Republic": ("czechia", "prague", "brno"), "Hungary": ("budapest",), "Greece": ("athens",), "Serbia": ("belgrade",),
    "Bulgaria": ("sofia",), "Croatia": ("zagreb",), "Ukraine": ("kyiv", "kiev", "lviv"), "Estonia": ("tallinn",), "Lithuania": ("vilnius",),
    "Latvia": ("riga",), "Sweden": ("stockholm", "gothenburg"), "Norway": ("oslo",), "Denmark": ("copenhagen",), "Finland": ("helsinki",),
    "Turkey": ("istanbul", "ankara", "türkiye"), "Israel": ("tel aviv",), "United Arab Emirates": ("uae", "dubai", "abu dhabi"),
    "Saudi Arabia": ("riyadh", "jeddah"), "Qatar": ("doha",), "Egypt": ("cairo",), "South Africa": ("cape town", "johannesburg"),
    "Nigeria": ("lagos",), "Kenya": ("nairobi",), "Morocco": ("casablanca",), "Ghana": ("accra",),
    "Singapore": (), "Malaysia": ("kuala lumpur",), "Indonesia": ("jakarta",), "Philippines": ("manila", "cebu"), "Vietnam": ("hanoi", "ho chi minh"),
    "Thailand": ("bangkok",), "Japan": ("tokyo", "osaka"), "South Korea": ("korea", "seoul"), "China": ("beijing", "shanghai", "shenzhen"),
    "Taiwan": ("taipei",), "Hong Kong": (), "Pakistan": ("karachi", "lahore", "islamabad"), "Bangladesh": ("dhaka",), "Sri Lanka": ("colombo",),
    "Nepal": ("kathmandu",), "Australia": ("sydney", "melbourne", "brisbane", "perth"), "New Zealand": ("auckland", "wellington"),
    "Brazil": ("brasil", "são paulo", "sao paulo"), "Mexico": ("mexico city", "guadalajara"), "Argentina": ("buenos aires",),
    "Colombia": ("bogota", "bogotá", "medellin"), "Chile": ("santiago",), "Peru": ("lima",), "Uruguay": ("montevideo",), "Costa Rica": (),
}
_EU = {"Ireland", "Germany", "France", "Spain", "Portugal", "Netherlands", "Belgium", "Austria", "Italy", "Poland", "Romania", "Czech Republic",
       "Hungary", "Greece", "Bulgaria", "Croatia", "Estonia", "Lithuania", "Latvia", "Sweden", "Denmark", "Finland"}
_EUROPE = _EU | {"United Kingdom", "Switzerland", "Norway", "Serbia", "Ukraine", "Turkey"}
_ASIA = {"India", "Singapore", "Malaysia", "Indonesia", "Philippines", "Vietnam", "Thailand", "Japan", "South Korea", "China", "Taiwan",
         "Hong Kong", "Pakistan", "Bangladesh", "Sri Lanka", "Nepal"}
_LATAM = {"Brazil", "Mexico", "Argentina", "Colombia", "Chile", "Peru", "Uruguay", "Costa Rica"}
_AFRICA = {"Egypt", "South Africa", "Nigeria", "Kenya", "Morocco", "Ghana"}
_MIDDLE_EAST = {"Israel", "United Arab Emirates", "Saudi Arabia", "Qatar", "Egypt", "Turkey"}
REGIONS: dict[str, tuple[tuple[str, ...], set[str]]] = {
    "Europe": (("europe", "eu", "european union", "eea"), _EUROPE), "EMEA": (("emea",), _EUROPE | _AFRICA | _MIDDLE_EAST),
    "APAC": (("apac", "asia pacific", "asia-pacific"), _ASIA | {"Australia", "New Zealand"}), "Asia": (("asia", "south asia"), _ASIA),
    "Latin America": (("latam", "latin america", "south america"), _LATAM), "North America": (("north america",), {"United States", "Canada", "Mexico"}),
    "Americas": (("americas",), _LATAM | {"United States", "Canada"}), "Africa": (("africa",), _AFRICA),
    "Middle East": (("middle east", "mena", "gcc"), _MIDDLE_EAST), "Oceania": (("oceania", "anz"), {"Australia", "New Zealand"}),
}
_PLACE = {name.lower(): name for name in COUNTRIES} | {a: n for n, al in COUNTRIES.items() for a in al}
_PLACE |= {a: r for r, (aliases, _) in REGIONS.items() for a in aliases}
_PLACE_RE = re.compile(r"(?<!\w)(" + "|".join(re.escape(p) for p in sorted(_PLACE, key=len, reverse=True)) + r")(?!\w)", re.I)
_WORLDWIDE = re.compile(r"\b(worldwide|anywhere(?! in (?!the world))( in the world)?|global(ly)?|international)\b", re.I)


# Other names of a city, and the cities of a state: a job in Kochi is a job in Kerala.
_SAME_CITY = (("kochi", "cochin", "ernakulam"), ("trivandrum", "thiruvananthapuram"), ("calicut", "kozhikode"), ("bangalore", "bengaluru"),
              ("gurgaon", "gurugram"), ("mysore", "mysuru"), ("delhi", "new delhi"))
_AREAS: dict[str, tuple[str, ...]] = {name: names for names in _SAME_CITY for name in names} | {
    "kerala": ("kochi", "cochin", "ernakulam", "trivandrum", "thiruvananthapuram", "calicut", "kozhikode", "thrissur", "kollam", "kannur",
               "kottayam", "palakkad", "malappuram", "alappuzha"),
    "karnataka": ("bangalore", "bengaluru", "mysore", "mysuru"), "tamil nadu": ("chennai", "coimbatore"), "telangana": ("hyderabad",),
    "maharashtra": ("mumbai", "pune", "nagpur"), "haryana": ("gurgaon", "gurugram"), "uttar pradesh": ("noida", "lucknow"),
    "gujarat": ("ahmedabad",), "west bengal": ("kolkata",),
}


_UPPER_ONLY = {"us", "sf", "eu", "ncr", "nyc", "anz"}  # "contact us" is not the United States


@dataclass(frozen=True)
class Place:
    countries: tuple[str, ...]  # country or region names
    worldwide: bool


def parse_place(text: str | None) -> Place:
    if not text:
        return Place((), False)
    names = dict.fromkeys(
        _PLACE[m.group(1).lower()] for m in _PLACE_RE.finditer(text)
        if m.group(1).lower() not in _UPPER_ONLY or m.group(1).isupper())
    return Place(tuple(names), bool(_WORLDWIDE.search(text)))


def in_area(wanted: str, location: str) -> bool:
    """True when `location` names the wanted city or state, by any of its names, or a known city of that state."""
    area = wanted.split(",")[0].strip().lower()
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", location, re.I) for name in _AREAS.get(area, ()))


def place_covers(places: list[str] | tuple[str, ...], country: str) -> bool:
    """True when `country` is one of `places` or belongs to one of the regions in it."""
    return any(p == country or country in REGIONS.get(p, ((), set()))[1] for p in places)


# Rough USD rates, used only to order and filter salaries in different currencies. Never shown as a salary.
USD_RATES = {"USD": 1.0, "EUR": 1.1, "GBP": 1.28, "INR": 0.0117, "CAD": 0.73, "AUD": 0.66, "SGD": 0.76, "CHF": 1.14, "JPY": 0.0067,
             "PLN": 0.26, "SEK": 0.097, "NOK": 0.093, "DKK": 0.147, "BRL": 0.18, "MXN": 0.054, "ZAR": 0.055, "AED": 0.272, "PHP": 0.0175,
             "PEN": 0.27, "NZD": 0.6, "HKD": 0.128, "ILS": 0.27, "PKR": 0.0036, "IDR": 0.000062, "MYR": 0.22, "CZK": 0.044}
PERIODS_PER_YEAR = {"year": 1, "month": 12, "week": 52, "fortnight": 26, "day": 260, "hour": 2080}


def annual_usd(amount: float | None, currency: str | None, period: str | None) -> float | None:
    if not amount or currency not in USD_RATES or period not in PERIODS_PER_YEAR:
        return None
    return round(amount * PERIODS_PER_YEAR[period] * USD_RATES[currency], 2)

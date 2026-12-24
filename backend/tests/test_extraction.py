import pytest

from app.utils.extract import education_requirement, employment_type, experience_range, split_skills, work_mode
from app.utils.taxonomy import SKILLS, canonical_skill, find_skills, mentions, parse_place, related_titles, role_relevance, seniority_of, skill_catalog
from app.utils.text import html_to_text, norm_company, norm_title, norm_url


@pytest.mark.parametrize(("text", "expected"), [
    ("3-5 years of experience in Python", (3, 5)),
    ("5+ years of professional experience. 2+ years working with AWS.", (5, None)),
    ("Minimum of two years experience", (2, None)),
    ("Freshers welcome", (0, 1)),
    ("Our company has 20 years of experience in banking", (None, None)),
    ("Founded 12 years ago, we have deep industry experience", (None, None)),
    ("We value curiosity and kindness.", (None, None)),
])
def test_experience_is_read_only_when_stated(text, expected):
    assert experience_range(text) == expected


def test_skills_are_split_by_section():
    skills = split_skills("Backend Developer (Python)", "About us\nWe use Kafka.\nRequirements:\n• Python and PostgreSQL\nNice to have:\n• Docker\n• GraphQL is a plus")
    assert set(skills.required) == {"Python", "PostgreSQL"}
    assert set(skills.preferred) == {"Docker", "GraphQL"}
    assert skills.mentioned == ["Kafka"]


def test_ordinary_words_are_not_skills():
    assert find_skills("You excel at go to market plans, express ideas and join the rest of us. Swift decisions spark joy.") == ["Swift"]
    assert set(find_skills("Go, C++, C#, Node.js, REST and .NET")) == {"Go", "C++", "C#", "Node.js", "REST APIs", ".NET"}


def test_every_known_skill_can_be_chosen_once():
    names = [s["name"] for group in skill_catalog() for s in group["skills"]]
    assert len(names) == len(set(names)) and set(SKILLS) | {"Go", "R", "C"} <= set(names)
    spellings = [a for group in skill_catalog() for s in group["skills"] for a in s["aliases"]]
    assert all(a == a.lower() for a in spellings)


def test_chosen_skills_are_found_in_other_spellings():
    assert [canonical_skill(s) for s in ("ML", "fast api", "Artificial Intelligence", "golang", "Odoo")] == ["Machine Learning", "FastAPI", "AI", "Go", "Odoo"]
    assert mentions("Generative AI", "Build GenAI features") and mentions("Machine Learning", "AI/ML team") and mentions("Odoo", "odoo developer")
    assert not mentions("Excel", "You excel at teamwork") and mentions("Excel", "Reports in Excel")
    assert not mentions("Machine Learning", "a 5 ml dose") and not mentions("AI", "Maintain said systems")


@pytest.mark.parametrize("title", ["Backend Developer", "Python Developer", "Junior Software Engineer", "Associate Backend Engineer", "API Developer",
                                   "FastAPI Developer", "Python Software Engineer"])
def test_related_titles_are_relevant(title):
    assert role_relevance("Python Backend Developer", title, {"Python"}) >= 0.8


@pytest.mark.parametrize("title", ["Account Executive, AI Sales", "Product Designer", "Business Development Manager", "Frontend Developer"])
def test_unrelated_titles_are_not(title):
    assert role_relevance("Python Backend Developer", title, {"Python"}) < 0.45


def test_other_language_lowers_relevance_and_unknown_roles_use_words():
    assert role_relevance("Python Backend Developer", "Java Backend Engineer", {"Python"}) < 0.6
    assert role_relevance("Veterinary Nurse", "Senior Veterinary Nurse") > 0.9
    assert role_relevance("Veterinary Nurse", "Software Engineer") == 0
    assert "Backend Developer" in related_titles("Python Backend Developer")


def test_places():
    assert parse_place("Bengaluru, Karnataka").countries == ("India",)
    assert parse_place("US only").countries == ("United States",)
    assert parse_place("Please contact us").countries == ()
    assert parse_place("Anywhere in the World").worldwide


def test_small_classifiers():
    assert seniority_of("Sr. Backend Engineer") == "senior"
    assert seniority_of("Software Engineering Intern") == "intern"
    assert seniority_of("Lead Generation Specialist") is None
    assert employment_type("Unbefristeter Arbeitsvertrag") == "full_time"
    assert employment_type("Praktikum / Internship") == "internship"
    assert employment_type(None) is None
    assert work_mode("Hybrid - London") == "hybrid"
    assert work_mode("London") is None
    assert education_requirement("Bachelor's degree or equivalent experience") == "Bachelor's degree or equivalent experience"
    assert education_requirement("No formal requirements") is None


def test_html_becomes_plain_text():
    text = html_to_text("<h2>Role</h2><script>alert(1)</script><p>Build&nbsp;APIs<br>daily</p><ul><li>One</li><li><p>Two</p></li></ul>")
    assert "alert" not in text and "<" not in text
    assert "• One\n• Two" in text
    assert html_to_text("&lt;p&gt;Escaped&lt;/p&gt;") == "Escaped"


def test_normal_forms():
    assert norm_company("Acme Pvt. Ltd.") == norm_company("ACME Inc") == "acme"
    assert norm_title("Sr. Back-End Engineer (m/w/d)") == norm_title("Senior Backend Engineer")
    assert norm_url("http://www.x.com/a/apply/?utm_source=z&gh_jid=3#top") == norm_url("https://x.com/a?gh_jid=3")
    assert norm_url("https://x.com/a?gh_jid=3") != norm_url("https://x.com/a?gh_jid=4")

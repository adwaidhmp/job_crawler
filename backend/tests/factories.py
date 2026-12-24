from app.schemas.search import SearchCriteria
from app.sources.base import build_job

LONG = ("<p>We build payment software used by thousands of shops. You will design and run backend services, review code, and work with product "
        "managers and designers to ship features every week. You will own services from design to production and take part in planning.</p>"
        "<h3>Requirements</h3><ul><li>1-2 years of experience with Python</li><li>Django or FastAPI</li><li>PostgreSQL</li></ul>"
        "<h3>Nice to have</h3><ul><li>Kubernetes</li></ul><p>We offer a flexible schedule, a learning budget and a friendly team.</p>")


def criteria(**overrides) -> SearchCriteria:
    values = {"role": "Python Backend Developer", "experience": "1-2", "skills": ["Python", "FastAPI", "Django", "PostgreSQL", "REST APIs", "Docker"], "locations": ["India"]}
    return SearchCriteria(**values | overrides)


def listing(**overrides):
    values = {"source_key": "remoteok", "external_id": "1", "url": "https://remoteok.com/remote-jobs/1000001", "title": "Backend Developer", "company": "Acme Inc",
              "description_html": LONG, "location": "Bengaluru, India"}
    return build_job(**values | overrides)

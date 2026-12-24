from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging

from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()
celery_app = Celery("jobhunter", broker=settings.redis_url, include=["app.workers.tasks"])
celery_app.conf.update(
    task_ignore_result=True, task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1, timezone="UTC",
    task_time_limit=settings.crawl_session_timeout + 120, broker_connection_retry_on_startup=True, worker_redirect_stdouts=False,
    broker_transport_options={"visibility_timeout": settings.crawl_session_timeout + 300},
    beat_schedule={
        "start-due-searches": {"task": "searches.dispatch_due", "schedule": 60},
        "recover-interrupted-searches": {"task": "searches.recover", "schedule": 120},
        "check-listings": {"task": "jobs.check_listings", "schedule": 3600},
        "purge-raw-payloads": {"task": "jobs.purge_payloads", "schedule": crontab(hour=3, minute=30)},
    },
)


@setup_logging.connect
def _logging(**_kwargs) -> None:
    configure_logging(settings.log_level, settings.log_json)

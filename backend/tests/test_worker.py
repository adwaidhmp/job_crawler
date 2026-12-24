def test_worker_tasks_run_services_and_queue_follow_ups(monkeypatch, database):
    """The Celery task bodies, called directly: new event loop, own connections, sessions handed to the queue."""
    from app.workers import tasks
    queued = []
    monkeypatch.setattr(tasks.run_search, "delay", queued.append)

    async def due():
        return [7, 8]

    monkeypatch.setattr(tasks.monitoring, "dispatch_due_searches", due)
    monkeypatch.setattr(tasks.monitoring, "recover_stale_sessions", due)
    tasks.dispatch_due()
    tasks.recover()
    assert queued == [7, 8, 7, 8]
    tasks.run_search(999_999)  # an unknown session is ignored
    tasks.purge_payloads()
    names = set(tasks.celery_app.tasks)
    assert {entry["task"] for entry in tasks.celery_app.conf.beat_schedule.values()} <= names

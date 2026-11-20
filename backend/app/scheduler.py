"""Runs the nightly job every day at 02:00 Bengaluru time (APScheduler).

Disabled with SCHEDULER_ENABLED=false (the tests do this).
"""
from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

log = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


def _job() -> None:
    from app.jobs import nightly

    summary = nightly.run()
    failed = [k for k, v in summary["steps"].items() if not v["ok"]]
    log.info("nightly job finished; failed steps: %s", failed or "none")


def start() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    _scheduler.add_job(_job, CronTrigger(hour=2, minute=0, timezone="Asia/Kolkata"), id="nightly",
                       max_instances=1, coalesce=True, misfire_grace_time=3600)
    _scheduler.start()


def stop() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def is_running() -> bool:
    return _scheduler is not None and _scheduler.running


def next_run() -> str | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job("nightly")
    return job.next_run_time.isoformat() if job and job.next_run_time else None

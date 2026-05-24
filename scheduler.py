from __future__ import annotations
from typing import Callable, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.job import Job

from db import Database

JOB_ID = "daily_run"


def _cron_to_trigger(cron: str) -> CronTrigger:
    parts = cron.split()
    if len(parts) != 5:
        raise ValueError(f"expected 5-field cron, got {cron!r}")
    minute, hour, dom, month, dow = parts
    return CronTrigger(minute=minute, hour=hour, day=dom, month=month, day_of_week=dow)


class RunScheduler:
    def __init__(self, *, db: Database, run_callback: Callable[[], None]):
        self.db = db
        self.run_callback = run_callback
        # misfire_grace_time=3600: if the process is down at the scheduled time
        # (e.g. crash/redeploy near 03:00) and comes back within an hour, the daily
        # job still fires instead of being silently skipped (default grace is 1s).
        # Set as a job default so reschedule_job() inherits it too.
        self.scheduler = BackgroundScheduler(
            job_defaults={"misfire_grace_time": 3600, "coalesce": True},
        )

    def start(self) -> None:
        cron = self.db.get_settings().schedule_cron
        self.scheduler.add_job(
            self.run_callback, trigger=_cron_to_trigger(cron),
            id=JOB_ID, replace_existing=True,
        )
        self.scheduler.start()

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def get_job(self) -> Optional[Job]:
        return self.scheduler.get_job(JOB_ID)

    def reschedule(self, cron: str) -> None:
        trigger = _cron_to_trigger(cron)
        self.scheduler.reschedule_job(JOB_ID, trigger=trigger)
        self.db.update_schedule(cron)

    def next_run_iso(self) -> Optional[str]:
        job = self.get_job()
        return job.next_run_time.isoformat() if job and job.next_run_time else None

from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
import secrets

from models import RunTrigger
from scheduler import _cron_to_trigger

security = HTTPBasic()


class ScheduleBody(BaseModel):
    schedule_cron: str


def build_router(db, orchestrator, scheduler, settings, run_in_background):
    """Mount API routes that close over app singletons."""
    r = APIRouter(prefix="/api")

    def _verify(creds: HTTPBasicCredentials = Depends(security)):
        ok_user = secrets.compare_digest(creds.username, settings.dashboard_user)
        ok_pass = secrets.compare_digest(creds.password, settings.dashboard_pass)
        if not (ok_user and ok_pass):
            raise HTTPException(401, "auth required",
                                headers={"WWW-Authenticate": "Basic"})

    @r.get("/health")
    def health():
        return {"ok": True}

    @r.get("/schedule")
    def get_schedule(_=Depends(_verify)):
        return {"schedule_cron": db.get_settings().schedule_cron,
                "next_run": scheduler.next_run_iso()}

    @r.put("/schedule")
    def put_schedule(body: ScheduleBody, _=Depends(_verify)):
        try:
            _cron_to_trigger(body.schedule_cron)
        except ValueError as e:
            raise HTTPException(400, str(e))
        scheduler.reschedule(body.schedule_cron)
        return {"schedule_cron": body.schedule_cron,
                "next_run": scheduler.next_run_iso()}

    @r.post("/run", status_code=202)
    def run_now(_=Depends(_verify)):
        if db.active_run() is not None:
            raise HTTPException(409, "a run is already in progress")
        run_id = run_in_background(trigger=RunTrigger.MANUAL)
        return {"run_id": run_id}

    @r.get("/runs")
    def list_runs(_=Depends(_verify)):
        runs = db.recent_runs(30)
        return {"runs": [_run_dict(r) for r in runs]}

    @r.get("/runs/active")
    def active_run(_=Depends(_verify)):
        ar = db.active_run()
        if not ar:
            return {"run": None}
        return {"run": _run_dict(ar),
                "events": [_event_dict(e) for e in db.get_events_for_run(ar.id)]}

    @r.get("/runs/{run_id}")
    def run_detail(run_id: int, _=Depends(_verify)):
        run = db.get_run(run_id)
        if not run:
            raise HTTPException(404, "run not found")
        return {"run": _run_dict(run),
                "events": [_event_dict(e) for e in db.get_events_for_run(run_id)]}

    return r


def _run_dict(r):
    return {
        "id": r.id,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "status": r.status.value,
        "trigger": r.trigger.value,
        "products_imported": r.products_imported,
        "error_message": r.error_message,
    }


def _event_dict(e):
    return {
        "id": e.id, "asin": e.asin, "step": e.step,
        "status": e.status.value, "message": e.message,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }

import base64
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient


def _auth_header(user="admin", pw="pw"):
    token = base64.b64encode(f"{user}:{pw}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOPIFY_STORE_DOMAIN", "test.myshopify.com")
    monkeypatch.setenv("SHOPIFY_CLIENT_ID", "test_client_id")
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET", "test_client_secret")
    monkeypatch.setenv("APIFY_TOKEN", "apify_test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    # Don't chdir — app.py mounts static/ relative to cwd; keep pytest cwd (repo root).
    # Override DB and image paths to live under tmp_path so tests don't touch real files.
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data.db"))
    monkeypatch.setenv("STATIC_IMAGE_DIR", str(tmp_path / "imgs"))

    import importlib
    import app as app_mod
    importlib.reload(app_mod)
    with TestClient(app_mod.app) as c:
        yield c


def test_health_no_auth(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_auth_required(client):
    r = client.get("/api/runs")
    assert r.status_code == 401


def test_get_schedule(client):
    r = client.get("/api/schedule", headers=_auth_header())
    assert r.status_code == 200
    assert r.json()["schedule_cron"] == "0 3 * * *"


def test_put_schedule_updates(client):
    r = client.put("/api/schedule",
                   headers=_auth_header(),
                   json={"schedule_cron": "30 4 * * *"})
    assert r.status_code == 200
    r2 = client.get("/api/schedule", headers=_auth_header())
    assert r2.json()["schedule_cron"] == "30 4 * * *"


def test_put_schedule_invalid_returns_400(client):
    r = client.put("/api/schedule",
                   headers=_auth_header(),
                   json={"schedule_cron": "not a cron"})
    assert r.status_code == 400


def test_run_now_triggers_orchestrator(client):
    """The endpoint creates the run row up front, returns its id immediately,
    and hands that run_id to the orchestrator on a worker thread (no polling)."""
    import app as app_mod

    captured = {}

    def fake_run(*, trigger, run_id=None):
        # The new contract: _run_in_background pre-creates the row and passes
        # run_id in. The orchestrator must NOT create a second row.
        captured["trigger"] = trigger
        captured["run_id"] = run_id
        return run_id

    app_mod.orchestrator.run = fake_run
    r = client.post("/api/run", headers=_auth_header())
    assert r.status_code == 202
    rid = r.json()["run_id"]
    assert isinstance(rid, int)
    # The endpoint's pre-created row is the one passed to the orchestrator.
    assert captured["run_id"] == rid


def test_run_now_blocked_if_active(client):
    import app as app_mod
    from models import RunTrigger
    app_mod.db.create_run(trigger=RunTrigger.MANUAL)  # leaves active
    r = client.post("/api/run", headers=_auth_header())
    assert r.status_code == 409


def test_get_runs_list(client):
    import app as app_mod
    from models import RunTrigger, RunStatus
    rid = app_mod.db.create_run(trigger=RunTrigger.SCHEDULED)
    app_mod.db.finish_run(rid, status=RunStatus.COMPLETED, products_imported=5)
    r = client.get("/api/runs", headers=_auth_header())
    assert r.status_code == 200
    assert len(r.json()["runs"]) == 1


def test_get_run_detail_with_events(client):
    import app as app_mod
    from models import RunTrigger, EventStatus
    rid = app_mod.db.create_run(trigger=RunTrigger.MANUAL)
    app_mod.db.log_event(rid, "B000", "scrape_detail", EventStatus.OK)
    r = client.get(f"/api/runs/{rid}", headers=_auth_header())
    assert r.status_code == 200
    body = r.json()
    assert body["run"]["id"] == rid
    assert len(body["events"]) == 1

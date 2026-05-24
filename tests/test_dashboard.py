import base64, pytest
from fastapi.testclient import TestClient


def _auth(): return {"Authorization": "Basic " + base64.b64encode(b"admin:pw").decode()}


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Dashboard tests need to stay in the repo root so Jinja2 finds templates/."""
    monkeypatch.setenv("SHOPIFY_STORE_DOMAIN", "x.myshopify.com")
    monkeypatch.setenv("SHOPIFY_CLIENT_ID", "test_client_id")
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET", "test_client_secret")
    monkeypatch.setenv("APIFY_TOKEN", "x")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data.db"))
    monkeypatch.setenv("STATIC_IMAGE_DIR", str(tmp_path / "imgs"))
    # Do NOT chdir — templates/ lives at the repo root where pytest is invoked.
    import importlib, app as app_mod
    importlib.reload(app_mod)
    with TestClient(app_mod.app) as c:
        yield c


def test_dashboard_root_loads(client):
    r = client.get("/", headers=_auth())
    assert r.status_code == 200
    body = r.text
    assert "Amazon" in body and "Schedule" in body and "Run Now" in body


def test_run_row_partial(client):
    import app as app_mod
    from models import RunTrigger, RunStatus
    rid = app_mod.db.create_run(trigger=RunTrigger.SCHEDULED)
    app_mod.db.finish_run(rid, status=RunStatus.COMPLETED, products_imported=10)
    r = client.get(f"/partials/runs/{rid}/row", headers=_auth())
    assert r.status_code == 200
    assert "completed" in r.text


def test_run_detail_partial(client):
    import app as app_mod
    from models import RunTrigger, EventStatus
    rid = app_mod.db.create_run(trigger=RunTrigger.MANUAL)
    app_mod.db.log_event(rid, "B000", "scrape_detail", EventStatus.OK, "fine")
    r = client.get(f"/partials/runs/{rid}/detail", headers=_auth())
    assert r.status_code == 200
    assert "scrape_detail" in r.text


# ---------------------------------------------------------------------------
# Settings page tests
# ---------------------------------------------------------------------------

def test_settings_get_loads(client, monkeypatch):
    """GET /settings returns 200 with the expected fields; secrets never echoed."""
    # DASHBOARD_PASS is already set to "pw" by the client fixture.
    # "pw" must NOT appear as a value in the rendered HTML.
    r = client.get("/settings", headers=_auth())
    assert r.status_code == 200
    body = r.text
    assert "Settings" in body
    assert "SHOPIFY_STORE_DOMAIN" in body
    assert "SHOPIFY_CLIENT_SECRET" in body
    # Secret value must never be echoed
    assert "pw" not in body  # DASHBOARD_PASS secret value


def test_settings_post_updates_env(tmp_path, monkeypatch):
    """POST /settings with a new plain-text value updates the .env file."""
    # Write a minimal .env for the test to mutate
    env_file = tmp_path / "test.env"
    env_file.write_text(
        "SHOPIFY_STORE_DOMAIN=old.myshopify.com\n"
        "SHOPIFY_CLIENT_ID=test_client_id\n"
        "SHOPIFY_CLIENT_SECRET=secret\n"
        "SHOPIFY_API_VERSION=2024-01\n"
        "APIFY_TOKEN=tok\n"
        "APIFY_MOVERS_ACTOR=act1\n"
        "APIFY_PRODUCT_ACTOR=act2\n"
        "OPENAI_API_KEY=sk-test\n"
        "OPENAI_MODEL=gpt-4o\n"
        "OPENAI_IMAGE_MODEL=dall-e-3\n"
        "DASHBOARD_USER=admin\n"
        "DASHBOARD_PASS=pw\n"
    )

    monkeypatch.setenv("SHOPIFY_STORE_DOMAIN", "old.myshopify.com")
    monkeypatch.setenv("SHOPIFY_CLIENT_ID", "test_client_id")
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET", "secret")
    monkeypatch.setenv("APIFY_TOKEN", "tok")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data.db"))
    monkeypatch.setenv("STATIC_IMAGE_DIR", str(tmp_path / "imgs"))
    monkeypatch.setenv("DOTENV_PATH", str(env_file))

    import importlib, app as app_mod
    importlib.reload(app_mod)
    from fastapi.testclient import TestClient
    with TestClient(app_mod.app) as c:
        r = c.post(
            "/settings",
            data={"SHOPIFY_STORE_DOMAIN": "new.myshopify.com"},
            headers=_auth(),
            follow_redirects=True,
        )
        assert r.status_code == 200
        # Check .env was actually updated
        updated = env_file.read_text()
        assert "SHOPIFY_STORE_DOMAIN=new.myshopify.com" in updated
        assert "old.myshopify.com" not in updated


def test_settings_post_secret_blank_keeps_current(tmp_path, monkeypatch):
    """POST /settings with a blank secret field leaves the existing value intact."""
    env_file = tmp_path / "test.env"
    env_file.write_text(
        "SHOPIFY_STORE_DOMAIN=x.myshopify.com\n"
        "SHOPIFY_CLIENT_ID=test_client_id\n"
        "SHOPIFY_CLIENT_SECRET=original_secret\n"
        "SHOPIFY_API_VERSION=2024-01\n"
        "APIFY_TOKEN=tok\n"
        "APIFY_MOVERS_ACTOR=act1\n"
        "APIFY_PRODUCT_ACTOR=act2\n"
        "OPENAI_API_KEY=sk-test\n"
        "OPENAI_MODEL=gpt-4o\n"
        "OPENAI_IMAGE_MODEL=dall-e-3\n"
        "DASHBOARD_USER=admin\n"
        "DASHBOARD_PASS=pw\n"
    )

    monkeypatch.setenv("SHOPIFY_STORE_DOMAIN", "x.myshopify.com")
    monkeypatch.setenv("SHOPIFY_CLIENT_ID", "test_client_id")
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET", "original_secret")
    monkeypatch.setenv("APIFY_TOKEN", "tok")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data.db"))
    monkeypatch.setenv("STATIC_IMAGE_DIR", str(tmp_path / "imgs"))
    monkeypatch.setenv("DOTENV_PATH", str(env_file))

    import importlib, app as app_mod
    importlib.reload(app_mod)
    from fastapi.testclient import TestClient
    with TestClient(app_mod.app) as c:
        # Submit with blank SHOPIFY_CLIENT_SECRET (leave empty = keep current)
        r = c.post(
            "/settings",
            data={"SHOPIFY_CLIENT_SECRET": ""},
            headers=_auth(),
            follow_redirects=True,
        )
        assert r.status_code == 200
        # The original secret must still be in the file
        updated = env_file.read_text()
        assert "SHOPIFY_CLIENT_SECRET=original_secret" in updated

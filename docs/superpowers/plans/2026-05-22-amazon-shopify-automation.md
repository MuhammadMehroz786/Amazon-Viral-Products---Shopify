# Amazon → Shopify Automation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python FastAPI service that scrapes Amazon Movers & Shakers daily, generates SEO copy with OpenAI and product images with Gemini, and publishes 10 products per run to a Shopify store with all variants, exposed through an HTMX dashboard.

**Architecture:** Single FastAPI process running under systemd on a VPS. SQLite for state. APScheduler in-process for the daily job. Pipeline modules (`apify_client`, `openai_writer`, `gemini_imager`, `shopify_publisher`) are pure I/O, orchestrated by `orchestrator.py`. Routes (`routes/api.py`, `routes/dashboard.py`) are the only callers of the orchestrator.

**Tech Stack:** Python 3.11, FastAPI, uvicorn, pydantic-settings, APScheduler, httpx, openai, google-generativeai, Pillow, Jinja2, HTMX + Tailwind via CDN, pytest, respx (HTTP mocking).

**Spec:** `docs/superpowers/specs/2026-05-22-amazon-shopify-automation-design.md` — read this first.

---

## Conventions for every task

- Use `python -m venv .venv && source .venv/bin/activate` if not already in a venv.
- All tests use `pytest` and the fixtures in `tests/conftest.py`.
- Use `respx` (not `unittest.mock`) for HTTP mocking — it works with `httpx`.
- Never call real Apify/OpenAI/Gemini/Shopify APIs in tests.
- Author commits as **Mehroz <mehroz.muneer@gmail.com>** (already configured in repo).
- Commit at the end of every task. Frequent commits are required.
- After every code change: run `pytest -q` for the file you touched.

---

## Task 1: Project scaffold and dependencies

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/.gitignore`
- Create: `/Users/apple/amazon-shopify-automation/requirements.txt`
- Create: `/Users/apple/amazon-shopify-automation/.env.example`
- Create: `/Users/apple/amazon-shopify-automation/README.md`
- Create: `/Users/apple/amazon-shopify-automation/Makefile`

- [ ] **Step 1: Create `.gitignore`**

```
.venv/
__pycache__/
*.pyc
.pytest_cache/
.coverage
data/data.db
data/data.db-journal
data/backups/
static/images/*.png
!static/images/.gitkeep
.env
.DS_Store
```

- [ ] **Step 2: Create `requirements.txt`**

```
fastapi==0.115.0
uvicorn[standard]==0.30.6
pydantic==2.9.2
pydantic-settings==2.5.2
jinja2==3.1.4
python-multipart==0.0.12
apscheduler==3.10.4
sqlalchemy==2.0.35
httpx==0.27.2
openai==1.51.2
google-generativeai==0.8.3
Pillow==10.4.0
python-dotenv==1.0.1
# dev
pytest==8.3.3
pytest-asyncio==0.24.0
respx==0.21.1
```

- [ ] **Step 3: Create `.env.example`** (full content from spec §9)

```
# Shopify
SHOPIFY_STORE_DOMAIN=yourstore.myshopify.com
SHOPIFY_ADMIN_TOKEN=shpat_xxxxx
SHOPIFY_API_VERSION=2025-01

# Apify
APIFY_TOKEN=apify_api_xxxxx
APIFY_MOVERS_ACTOR=junglee~amazon-bestsellers
APIFY_PRODUCT_ACTOR=junglee~amazon-product-scraper
AMAZON_SOURCE_URL=https://www.amazon.com/gp/movers-and-shakers

# OpenAI
OPENAI_API_KEY=sk-xxxxx
OPENAI_MODEL=gpt-4o-mini

# Gemini
GEMINI_API_KEY=xxxxx
GEMINI_IMAGE_MODEL=gemini-2.5-flash-image

# Pipeline
PRICE_MARKUP_PERCENT=30
PRODUCTS_PER_RUN=10
SCRAPE_BUFFER=30
DEFAULT_INVENTORY=100

# Dashboard
DASHBOARD_USER=admin
DASHBOARD_PASS=changeme
PORT=8090
```

- [ ] **Step 4: Create minimal `README.md`**

```markdown
# Amazon → Shopify Automation

Daily automation that imports top 10 Amazon Movers & Shakers into a Shopify store with AI-generated copy and images.

## Setup
1. `python -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and fill in keys
4. `make run`

## Test
`pytest -q`

See `docs/superpowers/specs/` for design and `docs/superpowers/plans/` for the build plan.
```

- [ ] **Step 5: Create `Makefile`**

```makefile
.PHONY: install run test deploy logs backup-db

install:
	python -m venv .venv && .venv/bin/pip install -r requirements.txt

run:
	.venv/bin/uvicorn app:app --host 127.0.0.1 --port $${PORT:-8090} --reload

test:
	.venv/bin/pytest -q

backup-db:
	mkdir -p data/backups && cp data/data.db data/backups/data-$$(date +%Y%m%d).db

deploy:
	git pull && .venv/bin/pip install -r requirements.txt && sudo systemctl restart amazon-shopify-automation
```

- [ ] **Step 6: Create directories and install**

```bash
cd /Users/apple/amazon-shopify-automation
mkdir -p pipeline routes templates/partials static/images data deploy tests
touch pipeline/__init__.py routes/__init__.py tests/__init__.py static/images/.gitkeep
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Expected: pip install completes with no errors.

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "chore: scaffold project structure and dependencies"
```

---

## Task 2: Config module (pydantic-settings)

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/config.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/conftest.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_config.py`

- [ ] **Step 1: Write failing test `tests/test_config.py`**

```python
import os
from config import Settings

def test_settings_loads_from_env(monkeypatch):
    monkeypatch.setenv("SHOPIFY_STORE_DOMAIN", "test.myshopify.com")
    monkeypatch.setenv("SHOPIFY_ADMIN_TOKEN", "shpat_test")
    monkeypatch.setenv("APIFY_TOKEN", "apify_test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    s = Settings(_env_file=None)
    assert s.shopify_store_domain == "test.myshopify.com"
    assert s.price_markup_percent == 30
    assert s.products_per_run == 10
    assert s.scrape_buffer == 30
    assert s.default_inventory == 100
    assert s.port == 8090

def test_settings_markup_multiplier():
    s = Settings(
        shopify_store_domain="x", shopify_admin_token="x",
        apify_token="x", openai_api_key="x", gemini_api_key="x",
        dashboard_pass="x", price_markup_percent=25,
        _env_file=None,
    )
    assert s.markup_multiplier() == 1.25
```

- [ ] **Step 2: Run test, verify it fails**

```bash
cd /Users/apple/amazon-shopify-automation && .venv/bin/pytest tests/test_config.py -v
```
Expected: `ModuleNotFoundError: No module named 'config'`

- [ ] **Step 3: Create `config.py`**

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Shopify
    shopify_store_domain: str
    shopify_admin_token: str
    shopify_api_version: str = "2025-01"

    # Apify
    apify_token: str
    apify_movers_actor: str = "junglee~amazon-bestsellers"
    apify_product_actor: str = "junglee~amazon-product-scraper"
    amazon_source_url: str = "https://www.amazon.com/gp/movers-and-shakers"

    # OpenAI
    openai_api_key: str
    openai_model: str = "gpt-4o-mini"

    # Gemini
    gemini_api_key: str
    gemini_image_model: str = "gemini-2.5-flash-image"

    # Pipeline
    price_markup_percent: int = 30
    products_per_run: int = 10
    scrape_buffer: int = 30
    default_inventory: int = 100

    # Dashboard
    dashboard_user: str = "admin"
    dashboard_pass: str
    port: int = 8090

    def markup_multiplier(self) -> float:
        return 1.0 + (self.price_markup_percent / 100.0)


def get_settings() -> Settings:
    return Settings()
```

- [ ] **Step 4: Create `tests/conftest.py`** (shared fixtures used by later tasks)

```python
import os
import tempfile
from pathlib import Path
import pytest
from config import Settings


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Fully-populated Settings safe for tests."""
    monkeypatch.chdir(tmp_path)
    return Settings(
        shopify_store_domain="test.myshopify.com",
        shopify_admin_token="shpat_test",
        apify_token="apify_test",
        openai_api_key="sk-test",
        gemini_api_key="g-test",
        dashboard_pass="pw",
        _env_file=None,
    )


@pytest.fixture
def tmp_db_path(tmp_path) -> Path:
    return tmp_path / "data.db"
```

- [ ] **Step 5: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_config.py -v
```
Expected: 2 passed.

- [ ] **Step 6: Commit**

```bash
git add config.py tests/conftest.py tests/test_config.py
git commit -m "feat(config): load settings from .env with pydantic-settings"
```

---

## Task 3: Database layer

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/models.py`
- Create: `/Users/apple/amazon-shopify-automation/db.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_db.py`

- [ ] **Step 1: Write failing test `tests/test_db.py`**

```python
from datetime import datetime
from db import Database
from models import RunStatus, RunTrigger, EventStatus


def test_init_creates_tables(tmp_db_path):
    db = Database(tmp_db_path)
    db.init_schema()
    # idempotent
    db.init_schema()
    settings_row = db.get_settings()
    assert settings_row.schedule_cron == "0 3 * * *"


def test_create_and_finish_run(tmp_db_path):
    db = Database(tmp_db_path); db.init_schema()
    run_id = db.create_run(trigger=RunTrigger.MANUAL)
    assert run_id == 1
    db.finish_run(run_id, status=RunStatus.COMPLETED, products_imported=10)
    run = db.get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    assert run.products_imported == 10
    assert run.finished_at is not None


def test_product_dedup(tmp_db_path):
    db = Database(tmp_db_path); db.init_schema()
    run_id = db.create_run(trigger=RunTrigger.SCHEDULED)
    assert db.product_exists("B000ASIN1") is False
    db.insert_product(asin="B000ASIN1", shopify_product_gid="gid://x/1",
                      shopify_handle="prod-1", title="Prod 1", run_id=run_id)
    assert db.product_exists("B000ASIN1") is True


def test_run_events(tmp_db_path):
    db = Database(tmp_db_path); db.init_schema()
    run_id = db.create_run(trigger=RunTrigger.MANUAL)
    db.log_event(run_id, "B000ASIN1", "scrape_detail", EventStatus.OK, "ok")
    db.log_event(run_id, "B000ASIN1", "publish", EventStatus.ERROR, "boom")
    events = db.get_events_for_run(run_id)
    assert len(events) == 2
    assert events[0].step == "scrape_detail"


def test_update_schedule(tmp_db_path):
    db = Database(tmp_db_path); db.init_schema()
    db.update_schedule("30 4 * * *")
    assert db.get_settings().schedule_cron == "30 4 * * *"


def test_recent_runs(tmp_db_path):
    db = Database(tmp_db_path); db.init_schema()
    for _ in range(3):
        db.create_run(trigger=RunTrigger.SCHEDULED)
    runs = db.recent_runs(limit=10)
    assert len(runs) == 3
    assert runs[0].id == 3  # newest first
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_db.py -v
```
Expected: `ModuleNotFoundError: No module named 'db'`

- [ ] **Step 3: Create `models.py`**

```python
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class RunTrigger(str, Enum):
    SCHEDULED = "scheduled"
    MANUAL = "manual"


class EventStatus(str, Enum):
    OK = "ok"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass
class Run:
    id: int
    started_at: datetime
    finished_at: Optional[datetime]
    status: RunStatus
    trigger: RunTrigger
    products_imported: int
    error_message: Optional[str]


@dataclass
class Product:
    asin: str
    shopify_product_gid: str
    shopify_handle: Optional[str]
    title: Optional[str]
    run_id: int
    created_at: datetime


@dataclass
class RunEvent:
    id: int
    run_id: int
    asin: Optional[str]
    step: str
    status: EventStatus
    message: Optional[str]
    created_at: datetime


@dataclass
class Settings:
    schedule_cron: str
    updated_at: datetime
```

- [ ] **Step 4: Create `db.py`**

```python
from __future__ import annotations
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from models import Run, Product, RunEvent, Settings, RunStatus, RunTrigger, EventStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  trigger TEXT NOT NULL,
  products_imported INTEGER NOT NULL DEFAULT 0,
  error_message TEXT
);
CREATE TABLE IF NOT EXISTS products (
  asin TEXT PRIMARY KEY,
  shopify_product_gid TEXT NOT NULL,
  shopify_handle TEXT,
  title TEXT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  asin TEXT,
  step TEXT NOT NULL,
  status TEXT NOT NULL,
  message TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  schedule_cron TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
INSERT OR IGNORE INTO settings (id, schedule_cron, updated_at)
  VALUES (1, '0 3 * * *', CURRENT_TIMESTAMP);
"""


def _now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(s) if s else None


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        return c

    def init_schema(self) -> None:
        with self._conn() as c:
            c.executescript(SCHEMA)

    # --- runs ---
    def create_run(self, *, trigger: RunTrigger) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO runs (started_at, status, trigger) VALUES (?, ?, ?)",
                (_now(), RunStatus.RUNNING.value, trigger.value),
            )
            return cur.lastrowid

    def finish_run(self, run_id: int, *, status: RunStatus,
                   products_imported: int = 0, error_message: Optional[str] = None) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE runs SET finished_at=?, status=?, products_imported=?, error_message=? WHERE id=?",
                (_now(), status.value, products_imported, error_message, run_id),
            )

    def get_run(self, run_id: int) -> Optional[Run]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            return _row_to_run(row) if row else None

    def active_run(self) -> Optional[Run]:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM runs WHERE status=? ORDER BY id DESC LIMIT 1",
                (RunStatus.RUNNING.value,),
            ).fetchone()
            return _row_to_run(row) if row else None

    def recent_runs(self, limit: int = 30) -> list[Run]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,),
            ).fetchall()
            return [_row_to_run(r) for r in rows]

    # --- products ---
    def product_exists(self, asin: str) -> bool:
        with self._conn() as c:
            row = c.execute("SELECT 1 FROM products WHERE asin=?", (asin,)).fetchone()
            return row is not None

    def insert_product(self, *, asin: str, shopify_product_gid: str,
                       shopify_handle: Optional[str], title: Optional[str],
                       run_id: int) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO products
                    (asin, shopify_product_gid, shopify_handle, title, run_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                (asin, shopify_product_gid, shopify_handle, title, run_id, _now()),
            )

    # --- events ---
    def log_event(self, run_id: int, asin: Optional[str], step: str,
                  status: EventStatus, message: Optional[str] = None) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO run_events (run_id, asin, step, status, message, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                (run_id, asin, step, status.value, message, _now()),
            )

    def get_events_for_run(self, run_id: int) -> list[RunEvent]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM run_events WHERE run_id=? ORDER BY id ASC", (run_id,),
            ).fetchall()
            return [
                RunEvent(
                    id=r["id"], run_id=r["run_id"], asin=r["asin"], step=r["step"],
                    status=EventStatus(r["status"]), message=r["message"],
                    created_at=_parse_dt(r["created_at"]),
                ) for r in rows
            ]

    # --- settings ---
    def get_settings(self) -> Settings:
        with self._conn() as c:
            row = c.execute("SELECT * FROM settings WHERE id=1").fetchone()
            return Settings(schedule_cron=row["schedule_cron"],
                            updated_at=_parse_dt(row["updated_at"]))

    def update_schedule(self, cron: str) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE settings SET schedule_cron=?, updated_at=? WHERE id=1",
                (cron, _now()),
            )


def _row_to_run(r: sqlite3.Row) -> Run:
    return Run(
        id=r["id"],
        started_at=_parse_dt(r["started_at"]),
        finished_at=_parse_dt(r["finished_at"]),
        status=RunStatus(r["status"]),
        trigger=RunTrigger(r["trigger"]),
        products_imported=r["products_imported"],
        error_message=r["error_message"],
    )
```

- [ ] **Step 5: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_db.py -v
```
Expected: 6 passed.

- [ ] **Step 6: Commit**

```bash
git add models.py db.py tests/test_db.py
git commit -m "feat(db): SQLite schema and CRUD for runs, products, events, settings"
```

---

## Task 4: Apify client (Movers & Shakers + product detail)

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/pipeline/apify_client.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_apify_client.py`

The Apify run-actor-sync REST endpoint we'll use:
`POST https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items?token={token}`

Body: actor input JSON. Response: dataset items array. We pin the response shape we depend on in a small adapter so tests can fix it.

- [ ] **Step 1: Write failing test `tests/test_apify_client.py`**

```python
import httpx, respx, pytest
from pipeline.apify_client import ApifyClient, ApifyError


@pytest.fixture
def client(settings):
    return ApifyClient(token=settings.apify_token,
                       movers_actor=settings.apify_movers_actor,
                       product_actor=settings.apify_product_actor)


@respx.mock
def test_fetch_movers_shakers_returns_asins(client, settings):
    url = "https://api.apify.com/v2/acts/junglee~amazon-bestsellers/run-sync-get-dataset-items"
    respx.post(url).mock(return_value=httpx.Response(200, json=[
        {"asin": "B000AAA111", "rank": 1, "url": "https://amazon.com/dp/B000AAA111"},
        {"asin": "B000BBB222", "rank": 2, "url": "https://amazon.com/dp/B000BBB222"},
    ]))
    asins = client.fetch_movers_shakers(source_url=settings.amazon_source_url, limit=30)
    assert asins == ["B000AAA111", "B000BBB222"]


@respx.mock
def test_fetch_product_detail_returns_shape(client):
    url = "https://api.apify.com/v2/acts/junglee~amazon-product-scraper/run-sync-get-dataset-items"
    respx.post(url).mock(return_value=httpx.Response(200, json=[{
        "asin": "B000AAA111",
        "title": "Cool Widget Pro",
        "brand": "Acme",
        "categories": ["Electronics", "Widgets"],
        "price": {"value": 49.99, "currency": "USD"},
        "features": ["Fast", "Quiet", "Lightweight"],
        "description": "A great widget.",
        "images": ["https://m.media-amazon.com/x.jpg"],
        "variants": [
            {"asin": "B000AAA111-R", "color": "Red", "size": "M", "price": 49.99},
            {"asin": "B000AAA111-B", "color": "Blue", "size": "M", "price": 49.99},
        ],
    }]))
    p = client.fetch_product_detail("B000AAA111")
    assert p.asin == "B000AAA111"
    assert p.title == "Cool Widget Pro"
    assert p.price_amount == 49.99
    assert p.price_currency == "USD"
    assert len(p.variants) == 2
    assert p.variants[0].options == {"color": "Red", "size": "M"}
    assert p.images[0].endswith(".jpg")


@respx.mock
def test_api_error_raises(client):
    url = "https://api.apify.com/v2/acts/junglee~amazon-bestsellers/run-sync-get-dataset-items"
    respx.post(url).mock(return_value=httpx.Response(500, text="server error"))
    with pytest.raises(ApifyError):
        client.fetch_movers_shakers(source_url="https://x", limit=10)
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_apify_client.py -v
```
Expected: `ModuleNotFoundError: No module named 'pipeline.apify_client'`

- [ ] **Step 3: Create `pipeline/apify_client.py`**

```python
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
import httpx


class ApifyError(Exception):
    pass


@dataclass
class ApifyVariant:
    asin: str
    price: Optional[float]
    options: dict[str, str]  # e.g. {"color": "Red", "size": "M"}


@dataclass
class ApifyProduct:
    asin: str
    title: str
    brand: Optional[str]
    categories: list[str]
    price_amount: Optional[float]
    price_currency: Optional[str]
    features: list[str]
    description: Optional[str]
    images: list[str]
    variants: list[ApifyVariant] = field(default_factory=list)


_VARIANT_KEYS = ("color", "size", "style", "pattern", "material", "flavor")


def _extract_options(raw: dict) -> dict[str, str]:
    return {k: raw[k] for k in _VARIANT_KEYS if k in raw and raw[k]}


class ApifyClient:
    BASE = "https://api.apify.com/v2"

    def __init__(self, *, token: str, movers_actor: str, product_actor: str,
                 timeout: float = 120.0):
        self.token = token
        self.movers_actor = movers_actor
        self.product_actor = product_actor
        self.timeout = timeout

    def _run_actor(self, actor_id: str, body: dict) -> list[dict]:
        url = f"{self.BASE}/acts/{actor_id}/run-sync-get-dataset-items"
        params = {"token": self.token}
        try:
            r = httpx.post(url, params=params, json=body, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise ApifyError(f"apify request failed: {e}") from e
        if r.status_code >= 400:
            raise ApifyError(f"apify {actor_id} returned {r.status_code}: {r.text[:200]}")
        return r.json()

    def fetch_movers_shakers(self, *, source_url: str, limit: int) -> list[str]:
        items = self._run_actor(self.movers_actor, {
            "startUrls": [{"url": source_url}],
            "maxItems": limit,
        })
        return [i["asin"] for i in items if i.get("asin")][:limit]

    def fetch_product_detail(self, asin: str) -> ApifyProduct:
        items = self._run_actor(self.product_actor, {
            "asins": [asin],
            "countryCode": "US",
        })
        if not items:
            raise ApifyError(f"no detail returned for asin={asin}")
        d = items[0]
        price = d.get("price") or {}
        return ApifyProduct(
            asin=d.get("asin", asin),
            title=d.get("title", ""),
            brand=d.get("brand"),
            categories=d.get("categories", []) or [],
            price_amount=price.get("value"),
            price_currency=price.get("currency"),
            features=d.get("features", []) or [],
            description=d.get("description"),
            images=d.get("images", []) or [],
            variants=[
                ApifyVariant(
                    asin=v.get("asin", ""),
                    price=v.get("price"),
                    options=_extract_options(v),
                )
                for v in (d.get("variants") or [])
            ],
        )
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_apify_client.py -v
```
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add pipeline/apify_client.py tests/test_apify_client.py
git commit -m "feat(apify): client for Movers&Shakers list and product detail"
```

---

## Task 5: OpenAI SEO writer (structured outputs)

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/pipeline/openai_writer.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_openai_writer.py`

We use `openai.OpenAI().chat.completions.parse(...)` with `response_format=<pydantic model>` so the response is guaranteed-shape.

- [ ] **Step 1: Write failing test**

```python
from unittest.mock import MagicMock, patch
import pytest
from pipeline.apify_client import ApifyProduct, ApifyVariant
from pipeline.openai_writer import OpenAIWriter, ProductCopy


@pytest.fixture
def sample_product():
    return ApifyProduct(
        asin="B000AAA111", title="Cool Widget Pro", brand="Acme",
        categories=["Electronics", "Widgets"],
        price_amount=49.99, price_currency="USD",
        features=["Fast", "Quiet"], description="A great widget.",
        images=["https://x/y.jpg"],
        variants=[ApifyVariant(asin="x", price=49.99, options={"color": "Red"})],
    )


def test_generate_copy_returns_product_copy(sample_product):
    fake_copy = ProductCopy(
        title="Cool Widget Pro — Fast Quiet Lightweight",
        description_html="<h2>Why it's great</h2><p>...</p>",
        bullet_features=["Fast", "Quiet", "Light", "Compact", "Durable"],
        seo_title="Cool Widget Pro | Fast & Quiet Widget",
        seo_description="Discover the Cool Widget Pro — fast, quiet, durable.",
        tags=["widget", "electronics", "acme", "compact", "quiet"],
        product_type="Widget",
    )

    fake_completion = MagicMock()
    fake_completion.choices = [MagicMock(message=MagicMock(parsed=fake_copy))]
    fake_client = MagicMock()
    fake_client.chat.completions.parse.return_value = fake_completion

    with patch("pipeline.openai_writer.OpenAI", return_value=fake_client):
        w = OpenAIWriter(api_key="sk-test", model="gpt-4o-mini")
        result = w.generate_copy(sample_product)

    assert result == fake_copy
    args, kwargs = fake_client.chat.completions.parse.call_args
    assert kwargs["model"] == "gpt-4o-mini"
    assert kwargs["response_format"] is ProductCopy
    # Prompt must mention the title and forbid Amazon references
    user_msg = kwargs["messages"][-1]["content"]
    assert "Cool Widget Pro" in user_msg
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_openai_writer.py -v
```
Expected: `ModuleNotFoundError`.

- [ ] **Step 3: Create `pipeline/openai_writer.py`**

```python
from __future__ import annotations
from pydantic import BaseModel, Field
from openai import OpenAI

from pipeline.apify_client import ApifyProduct


class ProductCopy(BaseModel):
    title: str = Field(..., max_length=70)
    description_html: str
    bullet_features: list[str] = Field(..., min_length=3, max_length=7)
    seo_title: str = Field(..., max_length=60)
    seo_description: str = Field(..., max_length=155)
    tags: list[str] = Field(..., min_length=3, max_length=10)
    product_type: str


_SYSTEM = """You are an expert e-commerce copywriter and SEO specialist.
Rewrite product details into original, conversion-focused store copy.

Hard rules:
- Never copy phrases verbatim from the input — always rewrite.
- Do not mention Amazon, reviews, ratings, or third-party retailers.
- Avoid unverifiable medical or safety claims.
- title: <=70 chars, include the primary keyword near the start.
- seo_title: <=60 chars (Google snippet width).
- seo_description: <=155 chars (Google snippet width).
- description_html: 250-400 words, semantic HTML using <h2>, <p>, <ul>, <li>.
  Use the primary keyword in the first paragraph and at least one <h2>.
- bullet_features: 5 short benefit-driven lines.
- tags: lowercase, 1-2 words each, useful for filtering.
- product_type: a single concise category label.
"""


def _user_prompt(p: ApifyProduct) -> str:
    return f"""Generate store copy for this product:

Title: {p.title}
Brand: {p.brand or "Generic"}
Category path: {" > ".join(p.categories) or "Uncategorized"}
Features:
{chr(10).join("- " + f for f in p.features) if p.features else "(none)"}
Description: {p.description or "(none)"}
Variant axes: {sorted({k for v in p.variants for k in v.options})}
"""


class OpenAIWriter:
    def __init__(self, *, api_key: str, model: str):
        self.client = OpenAI(api_key=api_key)
        self.model = model

    def generate_copy(self, product: ApifyProduct) -> ProductCopy:
        completion = self.client.chat.completions.parse(
            model=self.model,
            messages=[
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": _user_prompt(product)},
            ],
            response_format=ProductCopy,
        )
        return completion.choices[0].message.parsed
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_openai_writer.py -v
```
Expected: 1 passed.

- [ ] **Step 5: Commit**

```bash
git add pipeline/openai_writer.py tests/test_openai_writer.py
git commit -m "feat(openai): generate SEO copy via structured outputs"
```

---

## Task 6: Gemini image generator

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/pipeline/gemini_imager.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_gemini_imager.py`

The `google-generativeai` SDK image-gen call returns parts that include inline `image_bytes`. We isolate that call behind a tiny class so tests can mock it cleanly.

- [ ] **Step 1: Write failing test**

```python
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from pipeline.apify_client import ApifyProduct
from pipeline.gemini_imager import GeminiImager, GeneratedImages


@pytest.fixture
def sample_product():
    return ApifyProduct(
        asin="B000AAA111", title="Cool Widget Pro", brand="Acme",
        categories=["Electronics", "Widgets"],
        price_amount=49.99, price_currency="USD",
        features=[], description=None,
        images=["https://x/y.jpg"], variants=[],
    )


@patch("pipeline.gemini_imager.httpx.get")
@patch("pipeline.gemini_imager.genai")
def test_generate_writes_two_images(mock_genai, mock_httpx_get, tmp_path, sample_product):
    # Mock reference-image download
    mock_httpx_get.return_value = MagicMock(content=b"\x89PNG_FAKE", status_code=200,
                                            raise_for_status=lambda: None)
    # Mock genai generate_content -> returns object with parts[0].inline_data.data
    part = MagicMock()
    part.inline_data.data = b"\x89PNG_BYTES_HERO"
    response_hero = MagicMock(candidates=[MagicMock(content=MagicMock(parts=[part]))])
    part2 = MagicMock()
    part2.inline_data.data = b"\x89PNG_BYTES_LIFE"
    response_life = MagicMock(candidates=[MagicMock(content=MagicMock(parts=[part2]))])

    fake_model = MagicMock()
    fake_model.generate_content.side_effect = [response_hero, response_life]
    mock_genai.GenerativeModel.return_value = fake_model

    imager = GeminiImager(api_key="g-test", model="gemini-2.5-flash-image",
                          output_dir=tmp_path)
    result = imager.generate(sample_product)

    assert isinstance(result, GeneratedImages)
    assert result.hero_path.exists()
    assert result.lifestyle_path.exists()
    assert result.hero_path.read_bytes() == b"\x89PNG_BYTES_HERO"
    assert result.lifestyle_path.read_bytes() == b"\x89PNG_BYTES_LIFE"


@patch("pipeline.gemini_imager.httpx.get")
@patch("pipeline.gemini_imager.genai")
def test_generate_returns_none_paths_on_failure(mock_genai, mock_httpx_get, tmp_path, sample_product):
    mock_httpx_get.return_value = MagicMock(content=b"\x89PNG", status_code=200,
                                            raise_for_status=lambda: None)
    fake_model = MagicMock()
    fake_model.generate_content.side_effect = RuntimeError("api boom")
    mock_genai.GenerativeModel.return_value = fake_model

    imager = GeminiImager(api_key="g-test", model="gemini-2.5-flash-image",
                          output_dir=tmp_path)
    result = imager.generate(sample_product)
    assert result.hero_path is None
    assert result.lifestyle_path is None
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_gemini_imager.py -v
```
Expected: `ModuleNotFoundError`.

- [ ] **Step 3: Create `pipeline/gemini_imager.py`**

```python
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import httpx
import google.generativeai as genai

from pipeline.apify_client import ApifyProduct


@dataclass
class GeneratedImages:
    hero_path: Optional[Path]
    lifestyle_path: Optional[Path]


_CATEGORY_CONTEXT = {
    "kitchen": "modern kitchen",
    "home": "stylish modern living room",
    "electronics": "minimal desk setup",
    "beauty": "soft-lit bathroom shelf",
    "sports": "outdoor park",
    "toys": "bright child's playroom",
    "office": "clean home office",
    "garden": "sunlit garden",
}


def _lifestyle_context(categories: list[str]) -> str:
    joined = " ".join(categories).lower()
    for k, v in _CATEGORY_CONTEXT.items():
        if k in joined:
            return v
    return "clean modern lifestyle setting"


def _short_title(p: ApifyProduct) -> str:
    return (p.title or "the product").split(",")[0][:80]


def _hero_prompt(p: ApifyProduct) -> str:
    return (f"Studio product photograph of {_short_title(p)}, pure white background, "
            f"soft contact shadow, centered, 1:1 ratio, 2000x2000, e-commerce hero image, "
            f"no text, no watermark, no logos other than the product itself.")


def _lifestyle_prompt(p: ApifyProduct) -> str:
    ctx = _lifestyle_context(p.categories)
    return (f"{_short_title(p)} being used naturally in a {ctx}, natural lighting, "
            f"lifestyle photograph, 1:1 ratio, 2000x2000, no text, no watermark.")


class GeminiImager:
    def __init__(self, *, api_key: str, model: str, output_dir: Path):
        genai.configure(api_key=api_key)
        self.model_name = model
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _fetch_reference(self, url: str) -> Optional[bytes]:
        try:
            r = httpx.get(url, timeout=30.0)
            r.raise_for_status()
            return r.content
        except Exception:
            return None

    def _generate_one(self, prompt: str, reference_bytes: Optional[bytes],
                      out_path: Path) -> Optional[Path]:
        try:
            model = genai.GenerativeModel(self.model_name)
            parts: list = [prompt]
            if reference_bytes:
                parts.append({"mime_type": "image/jpeg", "data": reference_bytes})
            resp = model.generate_content(parts)
            data = resp.candidates[0].content.parts[0].inline_data.data
            out_path.write_bytes(data)
            return out_path
        except Exception:
            return None

    def generate(self, product: ApifyProduct) -> GeneratedImages:
        ref = self._fetch_reference(product.images[0]) if product.images else None
        hero_path = self.output_dir / f"{product.asin}_hero.png"
        life_path = self.output_dir / f"{product.asin}_lifestyle.png"
        hero = self._generate_one(_hero_prompt(product), ref, hero_path)
        life = self._generate_one(_lifestyle_prompt(product), ref, life_path)
        return GeneratedImages(hero_path=hero, lifestyle_path=life)
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_gemini_imager.py -v
```
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add pipeline/gemini_imager.py tests/test_gemini_imager.py
git commit -m "feat(gemini): generate hero and lifestyle images with reference"
```

---

## Task 7: Shopify publisher (GraphQL)

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/pipeline/shopify_publisher.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_shopify_publisher.py`

We split publishing into well-named helpers so each GraphQL mutation has its own test seam.

- [ ] **Step 1: Write failing test**

```python
from pathlib import Path
import httpx, respx, pytest
from pipeline.apify_client import ApifyProduct, ApifyVariant
from pipeline.openai_writer import ProductCopy
from pipeline.gemini_imager import GeneratedImages
from pipeline.shopify_publisher import ShopifyPublisher, ShopifyError


def _publisher(settings):
    return ShopifyPublisher(
        store_domain=settings.shopify_store_domain,
        admin_token=settings.shopify_admin_token,
        api_version=settings.shopify_api_version,
        default_inventory=settings.default_inventory,
        markup_multiplier=settings.markup_multiplier(),
    )


@pytest.fixture
def sample(tmp_path):
    p = ApifyProduct(
        asin="B000AAA111", title="Widget", brand="Acme",
        categories=["Electronics", "Widgets"],
        price_amount=10.00, price_currency="USD",
        features=["Fast"], description="x", images=["https://x/y.jpg"],
        variants=[
            ApifyVariant(asin="v1", price=10.00, options={"color": "Red", "size": "M"}),
            ApifyVariant(asin="v2", price=10.00, options={"color": "Blue", "size": "M"}),
        ],
    )
    copy = ProductCopy(
        title="Acme Widget — Fast", description_html="<p>x</p>",
        bullet_features=["A", "B", "C"], seo_title="Acme Widget",
        seo_description="A fast widget.", tags=["widget", "acme"],
        product_type="Widget",
    )
    hero = tmp_path / "hero.png"; hero.write_bytes(b"\x89PNG_HERO")
    life = tmp_path / "life.png"; life.write_bytes(b"\x89PNG_LIFE")
    images = GeneratedImages(hero_path=hero, lifestyle_path=life)
    return p, copy, images


@respx.mock
def test_publish_makes_expected_graphql_calls(settings, sample):
    p, copy, images = sample
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"

    # Sequence of responses keyed by the mutation name found in the request body
    def handler(request):
        body = request.content.decode()
        if "productCreate" in body and "productOptionsCreate" not in body:
            return httpx.Response(200, json={"data": {"productCreate": {
                "product": {"id": "gid://shopify/Product/1", "handle": "acme-widget"},
                "userErrors": []}}})
        if "productOptionsCreate" in body:
            return httpx.Response(200, json={"data": {"productOptionsCreate": {
                "userErrors": []}}})
        if "productVariantsBulkCreate" in body:
            return httpx.Response(200, json={"data": {"productVariantsBulkCreate": {
                "productVariants": [{"id": "gid://shopify/ProductVariant/11"},
                                     {"id": "gid://shopify/ProductVariant/12"}],
                "userErrors": []}}})
        if "stagedUploadsCreate" in body:
            return httpx.Response(200, json={"data": {"stagedUploadsCreate": {
                "stagedTargets": [{
                    "url": "https://staging.shopifycdn.com/upload",
                    "resourceUrl": "https://staging.shopifycdn.com/resource/x",
                    "parameters": [{"name": "key", "value": "abc"}]}],
                "userErrors": []}}})
        if "productCreateMedia" in body:
            return httpx.Response(200, json={"data": {"productCreateMedia": {
                "media": [{"id": "gid://shopify/Media/m1"}],
                "mediaUserErrors": []}}})
        if "publishablePublish" in body:
            return httpx.Response(200, json={"data": {"publishablePublish": {
                "publishable": {"availablePublicationsCount": {"count": 1}},
                "userErrors": []}}})
        if "publicationsQuery" in body or "publications(first" in body:
            return httpx.Response(200, json={"data": {"publications": {"edges": [
                {"node": {"id": "gid://shopify/Publication/online-store",
                          "name": "Online Store"}}]}}})
        return httpx.Response(200, json={"data": {}})

    respx.post(gql_url).mock(side_effect=handler)
    # Staging URL upload (PUT) — Shopify uses POST with form fields actually, but the
    # publisher uses requests as documented for staged uploads; here we accept POST.
    respx.post("https://staging.shopifycdn.com/upload").mock(
        return_value=httpx.Response(201))

    pub = _publisher(settings)
    result = pub.publish(product=p, copy=copy, images=images)

    assert result.shopify_product_gid == "gid://shopify/Product/1"
    assert result.shopify_handle == "acme-widget"


@respx.mock
def test_publish_raises_on_user_errors(settings, sample):
    p, copy, images = sample
    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"
    respx.post(gql_url).mock(return_value=httpx.Response(200, json={"data": {
        "productCreate": {"product": None,
                          "userErrors": [{"field": ["title"], "message": "is blank"}]}}}))
    pub = _publisher(settings)
    with pytest.raises(ShopifyError):
        pub.publish(product=p, copy=copy, images=images)


def test_variant_price_applies_markup(settings, sample):
    p, copy, images = sample
    pub = _publisher(settings)  # markup defaults 30% -> 1.30
    inputs = pub._build_variant_inputs(p, option_names=["Color", "Size"])
    assert inputs[0]["price"] == "13.00"
    assert inputs[0]["optionValues"] == [{"optionName": "Color", "name": "Red"},
                                          {"optionName": "Size", "name": "M"}]


@respx.mock
def test_publish_no_variants_updates_default_variant(settings, tmp_path):
    """Products with no Amazon variants must still get our price on the
    auto-created default variant."""
    p = ApifyProduct(
        asin="B000NOVAR", title="Single Widget", brand="Acme",
        categories=["Electronics"], price_amount=20.00, price_currency="USD",
        features=[], description="x", images=[], variants=[],  # no variants
    )
    copy = ProductCopy(
        title="Single Widget", description_html="<p>x</p>",
        bullet_features=["A", "B", "C"], seo_title="Single Widget",
        seo_description="A widget.", tags=["widget"], product_type="Widget",
    )
    images = GeneratedImages(hero_path=None, lifestyle_path=None)

    gql_url = f"https://{settings.shopify_store_domain}/admin/api/{settings.shopify_api_version}/graphql.json"
    seen: list[str] = []

    def handler(request):
        body = request.content.decode()
        if "productCreate(" in body and "productOptionsCreate" not in body:
            seen.append("create")
            return httpx.Response(200, json={"data": {"productCreate": {
                "product": {"id": "gid://shopify/Product/9", "handle": "single-widget"},
                "userErrors": []}}})
        if "getDefault" in body or "product(id:" in body:
            seen.append("getDefault")
            return httpx.Response(200, json={"data": {"product": {
                "variants": {"edges": [{"node": {"id": "gid://shopify/ProductVariant/99"}}]}}}})
        if "productVariantsBulkUpdate" in body:
            seen.append("update")
            return httpx.Response(200, json={"data": {"productVariantsBulkUpdate": {
                "userErrors": []}}})
        if "publicationsQuery" in body or "publications(first" in body:
            return httpx.Response(200, json={"data": {"publications": {"edges": []}}})
        return httpx.Response(200, json={"data": {}})

    respx.post(gql_url).mock(side_effect=handler)
    pub = _publisher(settings)
    pub.publish(product=p, copy=copy, images=images)
    assert "create" in seen and "getDefault" in seen and "update" in seen
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_shopify_publisher.py -v
```
Expected: `ModuleNotFoundError`.

- [ ] **Step 3: Create `pipeline/shopify_publisher.py`**

```python
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import httpx

from pipeline.apify_client import ApifyProduct
from pipeline.openai_writer import ProductCopy
from pipeline.gemini_imager import GeneratedImages


class ShopifyError(Exception):
    pass


@dataclass
class PublishResult:
    shopify_product_gid: str
    shopify_handle: Optional[str]


_OPTION_LABELS = {"color": "Color", "size": "Size", "style": "Style",
                  "pattern": "Pattern", "material": "Material", "flavor": "Flavor"}


class ShopifyPublisher:
    SHOPIFY_VARIANT_LIMIT = 100

    def __init__(self, *, store_domain: str, admin_token: str, api_version: str,
                 default_inventory: int, markup_multiplier: float,
                 timeout: float = 60.0):
        self.store_domain = store_domain
        self.admin_token = admin_token
        self.api_version = api_version
        self.default_inventory = default_inventory
        self.markup_multiplier = markup_multiplier
        self.timeout = timeout

    # --- low level ---
    def _gql(self, query: str, variables: dict) -> dict:
        url = f"https://{self.store_domain}/admin/api/{self.api_version}/graphql.json"
        headers = {"X-Shopify-Access-Token": self.admin_token,
                   "Content-Type": "application/json"}
        try:
            r = httpx.post(url, headers=headers,
                           json={"query": query, "variables": variables},
                           timeout=self.timeout)
        except httpx.HTTPError as e:
            raise ShopifyError(f"http error: {e}") from e
        if r.status_code >= 400:
            raise ShopifyError(f"shopify {r.status_code}: {r.text[:300]}")
        body = r.json()
        if "errors" in body:
            raise ShopifyError(f"graphql errors: {body['errors']}")
        return body["data"]

    def _check_user_errors(self, payload: dict, key: str) -> None:
        errs = (payload.get(key, {}) or {}).get("userErrors") or []
        if errs:
            raise ShopifyError(f"{key} userErrors: {errs}")

    # --- inputs ---
    def _option_names(self, product: ApifyProduct) -> list[str]:
        keys: list[str] = []
        for v in product.variants:
            for k in v.options:
                if k not in keys:
                    keys.append(k)
        return [_OPTION_LABELS.get(k, k.title()) for k in keys]

    def _build_variant_inputs(self, product: ApifyProduct,
                              option_names: list[str]) -> list[dict]:
        # Map keys (lowercase) -> option label (display name) preserving order
        ordered_keys: list[str] = []
        for v in product.variants:
            for k in v.options:
                if k not in ordered_keys:
                    ordered_keys.append(k)
        label_for = {k: _OPTION_LABELS.get(k, k.title()) for k in ordered_keys}

        base_price = product.price_amount or 0.0
        out: list[dict] = []
        for v in product.variants[: self.SHOPIFY_VARIANT_LIMIT]:
            unit_price = (v.price if v.price is not None else base_price) * self.markup_multiplier
            out.append({
                "price": f"{unit_price:.2f}",
                "sku": f"{product.asin}-{v.asin}" if v.asin else product.asin,
                "inventoryQuantities": [{"availableQuantity": self.default_inventory,
                                          "locationId": None}],
                "optionValues": [{"optionName": label_for[k], "name": v.options[k]}
                                  for k in ordered_keys if k in v.options],
            })
        return out

    # --- mutations ---
    def _product_create(self, copy: ProductCopy, vendor: str) -> tuple[str, Optional[str]]:
        q = """mutation productCreate($input: ProductInput!) {
            productCreate(input: $input) {
                product { id handle }
                userErrors { field message }
            }
        }"""
        input_ = {
            "title": copy.title,
            "descriptionHtml": copy.description_html,
            "vendor": vendor,
            "productType": copy.product_type,
            "status": "ACTIVE",
            "tags": copy.tags,
            "seo": {"title": copy.seo_title, "description": copy.seo_description},
        }
        data = self._gql(q, {"input": input_})
        self._check_user_errors(data, "productCreate")
        prod = data["productCreate"]["product"]
        return prod["id"], prod.get("handle")

    def _options_create(self, product_gid: str, option_names: list[str]) -> None:
        if not option_names:
            return
        q = """mutation productOptionsCreate($productId: ID!, $options: [OptionCreateInput!]!) {
            productOptionsCreate(productId: $productId, options: $options) {
                userErrors { field message }
            }
        }"""
        data = self._gql(q, {
            "productId": product_gid,
            "options": [{"name": n} for n in option_names],
        })
        self._check_user_errors(data, "productOptionsCreate")

    def _variants_bulk_create(self, product_gid: str, variants: list[dict]) -> None:
        if not variants:
            return
        # Strip locationId=None (Shopify will use default location)
        cleaned = []
        for v in variants:
            v = dict(v)
            v.pop("inventoryQuantities", None)
            cleaned.append(v)
        q = """mutation productVariantsBulkCreate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
            productVariantsBulkCreate(productId: $productId, variants: $variants) {
                productVariants { id }
                userErrors { field message }
            }
        }"""
        data = self._gql(q, {"productId": product_gid, "variants": cleaned})
        self._check_user_errors(data, "productVariantsBulkCreate")

    def _upload_image(self, path: Path) -> Optional[str]:
        q_stage = """mutation stagedUploadsCreate($input: [StagedUploadInput!]!) {
            stagedUploadsCreate(input: $input) {
                stagedTargets { url resourceUrl parameters { name value } }
                userErrors { field message }
            }
        }"""
        data = self._gql(q_stage, {"input": [{
            "filename": path.name, "mimeType": "image/png",
            "resource": "IMAGE", "httpMethod": "POST",
        }]})
        self._check_user_errors(data, "stagedUploadsCreate")
        target = data["stagedUploadsCreate"]["stagedTargets"][0]
        files = {p["name"]: (None, p["value"]) for p in target["parameters"]}
        files["file"] = (path.name, path.read_bytes(), "image/png")
        try:
            r = httpx.post(target["url"], files=files, timeout=self.timeout)
            if r.status_code >= 400:
                return None
        except httpx.HTTPError:
            return None
        return target["resourceUrl"]

    def _attach_media(self, product_gid: str, resource_urls: list[str]) -> None:
        if not resource_urls:
            return
        q = """mutation productCreateMedia($productId: ID!, $media: [CreateMediaInput!]!) {
            productCreateMedia(productId: $productId, media: $media) {
                media { id }
                mediaUserErrors { field message }
            }
        }"""
        data = self._gql(q, {
            "productId": product_gid,
            "media": [{"originalSource": u, "mediaContentType": "IMAGE"} for u in resource_urls],
        })
        errs = (data.get("productCreateMedia", {}) or {}).get("mediaUserErrors") or []
        if errs:
            raise ShopifyError(f"productCreateMedia errors: {errs}")

    def _update_default_variant_price(self, product_gid: str,
                                       product: ApifyProduct) -> None:
        """For products with no variants, set the auto-created default variant's price."""
        base = (product.price_amount or 0.0) * self.markup_multiplier
        q_get = """query getDefault($id: ID!) {
            product(id: $id) { variants(first: 1) { edges { node { id } } } }
        }"""
        data = self._gql(q_get, {"id": product_gid})
        edges = ((data.get("product") or {}).get("variants") or {}).get("edges") or []
        if not edges:
            return
        variant_id = edges[0]["node"]["id"]
        q_upd = """mutation productVariantsBulkUpdate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
            productVariantsBulkUpdate(productId: $productId, variants: $variants) {
                userErrors { field message }
            }
        }"""
        data = self._gql(q_upd, {
            "productId": product_gid,
            "variants": [{"id": variant_id,
                          "price": f"{base:.2f}",
                          "sku": product.asin}],
        })
        self._check_user_errors(data, "productVariantsBulkUpdate")

    def _online_store_publication_id(self) -> Optional[str]:
        q = """query publicationsQuery { publications(first: 25) {
            edges { node { id name } } } }"""
        data = self._gql(q, {})
        for edge in data["publications"]["edges"]:
            if edge["node"]["name"] == "Online Store":
                return edge["node"]["id"]
        return None

    def _publish_to_online_store(self, product_gid: str) -> None:
        pub_id = self._online_store_publication_id()
        if not pub_id:
            return
        q = """mutation publishablePublish($id: ID!, $input: [PublicationInput!]!) {
            publishablePublish(id: $id, input: $input) {
                publishable { availablePublicationsCount { count } }
                userErrors { field message }
            }
        }"""
        data = self._gql(q, {"id": product_gid, "input": [{"publicationId": pub_id}]})
        self._check_user_errors(data, "publishablePublish")

    # --- orchestration ---
    def publish(self, *, product: ApifyProduct, copy: ProductCopy,
                images: GeneratedImages) -> PublishResult:
        vendor = product.brand or "Generic"
        gid, handle = self._product_create(copy, vendor)

        option_names = self._option_names(product)
        if option_names:
            self._options_create(gid, option_names)
            self._variants_bulk_create(
                gid, self._build_variant_inputs(product, option_names))
        else:
            # No Amazon variants: update the auto-created default variant with our price.
            self._update_default_variant_price(gid, product)

        resource_urls: list[str] = []
        for path in (images.hero_path, images.lifestyle_path):
            if path is None:
                continue
            r = self._upload_image(path)
            if r:
                resource_urls.append(r)
        if resource_urls:
            self._attach_media(gid, resource_urls)

        self._publish_to_online_store(gid)
        return PublishResult(shopify_product_gid=gid, shopify_handle=handle)
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_shopify_publisher.py -v
```
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add pipeline/shopify_publisher.py tests/test_shopify_publisher.py
git commit -m "feat(shopify): GraphQL publisher with variants, media, and publish"
```

---

## Task 8: Orchestrator (the run loop)

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/pipeline/orchestrator.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_orchestrator.py`

This is the only file that knows the order of pipeline steps and the error policy.

- [ ] **Step 1: Write failing test**

```python
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from db import Database
from models import RunStatus, RunTrigger, EventStatus
from pipeline.apify_client import ApifyProduct, ApifyVariant
from pipeline.openai_writer import ProductCopy
from pipeline.gemini_imager import GeneratedImages
from pipeline.shopify_publisher import PublishResult, ShopifyError
from pipeline.orchestrator import Orchestrator


def _ap(asin: str) -> ApifyProduct:
    return ApifyProduct(
        asin=asin, title=f"P {asin}", brand="Acme",
        categories=["Electronics"], price_amount=10.0, price_currency="USD",
        features=[], description=None, images=[],
        variants=[ApifyVariant(asin="v", price=10.0, options={"color": "Red"})],
    )


def _copy() -> ProductCopy:
    return ProductCopy(title="t", description_html="d",
                       bullet_features=["a", "b", "c"], seo_title="s",
                       seo_description="x", tags=["a", "b", "c"], product_type="T")


@pytest.fixture
def orch(tmp_db_path):
    db = Database(tmp_db_path); db.init_schema()
    apify = MagicMock()
    writer = MagicMock()
    imager = MagicMock()
    pub = MagicMock()
    o = Orchestrator(db=db, apify=apify, writer=writer, imager=imager,
                     publisher=pub, products_per_run=3, scrape_buffer=10)
    return o, db, apify, writer, imager, pub


def test_run_completes_with_three_products(orch):
    o, db, apify, writer, imager, pub = orch
    apify.fetch_movers_shakers.return_value = ["A1", "A2", "A3"]
    apify.fetch_product_detail.side_effect = [_ap("A1"), _ap("A2"), _ap("A3")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(hero_path=None, lifestyle_path=None)
    pub.publish.side_effect = [
        PublishResult(shopify_product_gid=f"gid://x/{i}", shopify_handle=f"h{i}")
        for i in range(3)
    ]

    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    assert run.status == RunStatus.COMPLETED
    assert run.products_imported == 3


def test_dedup_skips_existing_and_continues(orch):
    o, db, apify, writer, imager, pub = orch
    # Pre-seed A1 as already imported
    rid_seed = db.create_run(trigger=RunTrigger.MANUAL)
    db.insert_product(asin="A1", shopify_product_gid="old", shopify_handle="h",
                      title="t", run_id=rid_seed)
    db.finish_run(rid_seed, status=RunStatus.COMPLETED, products_imported=1)

    apify.fetch_movers_shakers.return_value = ["A1", "A2", "A3", "A4"]
    apify.fetch_product_detail.side_effect = [_ap("A2"), _ap("A3"), _ap("A4")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(None, None)
    pub.publish.side_effect = [
        PublishResult(shopify_product_gid=f"gid://x/{i}", shopify_handle=f"h{i}")
        for i in range(3)
    ]

    run_id = o.run(trigger=RunTrigger.SCHEDULED)
    run = db.get_run(run_id)
    assert run.products_imported == 3
    events = db.get_events_for_run(run_id)
    assert any(e.step == "dedup" and e.status == EventStatus.SKIPPED for e in events)


def test_failed_product_does_not_abort_run(orch):
    o, db, apify, writer, imager, pub = orch
    apify.fetch_movers_shakers.return_value = ["A1", "A2", "A3", "A4"]
    apify.fetch_product_detail.side_effect = [_ap("A1"), _ap("A2"), _ap("A3"), _ap("A4")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(None, None)
    pub.publish.side_effect = [
        PublishResult("gid://x/1", "h1"),
        ShopifyError("boom on A2"),
        PublishResult("gid://x/3", "h3"),
        PublishResult("gid://x/4", "h4"),
    ]

    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    assert run.products_imported == 3
    assert run.status == RunStatus.COMPLETED


def test_run_marked_failed_if_scrape_list_fails(orch):
    o, db, apify, writer, imager, pub = orch
    apify.fetch_movers_shakers.side_effect = RuntimeError("apify down")
    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    assert run.status == RunStatus.FAILED
    assert "apify down" in (run.error_message or "")


def test_run_partial_when_fewer_imports_than_target(orch):
    o, db, apify, writer, imager, pub = orch
    apify.fetch_movers_shakers.return_value = ["A1", "A2"]   # only 2 from list, target=3
    apify.fetch_product_detail.side_effect = [_ap("A1"), _ap("A2")]
    writer.generate_copy.return_value = _copy()
    imager.generate.return_value = GeneratedImages(None, None)
    pub.publish.side_effect = [
        PublishResult("gid://x/1", "h1"),
        PublishResult("gid://x/2", "h2"),
    ]
    run_id = o.run(trigger=RunTrigger.MANUAL)
    run = db.get_run(run_id)
    assert run.status == RunStatus.PARTIAL
    assert run.products_imported == 2
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_orchestrator.py -v
```
Expected: `ModuleNotFoundError`.

- [ ] **Step 3: Create `pipeline/orchestrator.py`**

```python
from __future__ import annotations
from dataclasses import dataclass
import logging

from db import Database
from models import RunStatus, RunTrigger, EventStatus
from pipeline.apify_client import ApifyClient, ApifyError
from pipeline.openai_writer import OpenAIWriter
from pipeline.gemini_imager import GeminiImager
from pipeline.shopify_publisher import ShopifyPublisher, ShopifyError

log = logging.getLogger(__name__)


@dataclass
class Orchestrator:
    db: Database
    apify: ApifyClient
    writer: OpenAIWriter
    imager: GeminiImager
    publisher: ShopifyPublisher
    products_per_run: int
    scrape_buffer: int
    source_url: str = "https://www.amazon.com/gp/movers-and-shakers"

    def run(self, *, trigger: RunTrigger) -> int:
        run_id = self.db.create_run(trigger=trigger)
        log.info("Run %s started (trigger=%s)", run_id, trigger.value)

        # 1) Scrape the list
        try:
            asins = self.apify.fetch_movers_shakers(
                source_url=self.source_url, limit=self.scrape_buffer)
            self.db.log_event(run_id, None, "scrape_list",
                              EventStatus.OK, f"fetched {len(asins)} asins")
        except Exception as e:
            self.db.log_event(run_id, None, "scrape_list",
                              EventStatus.ERROR, str(e))
            self.db.finish_run(run_id, status=RunStatus.FAILED,
                               products_imported=0, error_message=str(e))
            return run_id

        # 2) Process each ASIN until target reached or list exhausted
        imported = 0
        for asin in asins:
            if imported >= self.products_per_run:
                break
            if self._process_asin(run_id, asin):
                imported += 1

        # 3) Finalize status
        if imported >= self.products_per_run:
            status = RunStatus.COMPLETED
        elif imported > 0:
            status = RunStatus.PARTIAL
        else:
            status = RunStatus.FAILED
        self.db.finish_run(run_id, status=status, products_imported=imported)
        log.info("Run %s finished status=%s imported=%s", run_id, status.value, imported)
        return run_id

    def _process_asin(self, run_id: int, asin: str) -> bool:
        # Dedup
        if self.db.product_exists(asin):
            self.db.log_event(run_id, asin, "dedup", EventStatus.SKIPPED,
                              "already imported")
            return False
        # Detail
        try:
            product = self.apify.fetch_product_detail(asin)
            self.db.log_event(run_id, asin, "scrape_detail", EventStatus.OK)
        except Exception as e:
            self.db.log_event(run_id, asin, "scrape_detail", EventStatus.ERROR, str(e))
            return False
        # Copy
        try:
            copy = self.writer.generate_copy(product)
            self.db.log_event(run_id, asin, "write_copy", EventStatus.OK)
        except Exception as e:
            self.db.log_event(run_id, asin, "write_copy", EventStatus.ERROR, str(e))
            return False
        # Images (non-blocking on failure — publish still proceeds)
        try:
            images = self.imager.generate(product)
            status = EventStatus.OK if (images.hero_path or images.lifestyle_path) else EventStatus.ERROR
            self.db.log_event(run_id, asin, "gen_images", status,
                              "hero+lifestyle" if status == EventStatus.OK else "both failed")
        except Exception as e:
            from pipeline.gemini_imager import GeneratedImages
            images = GeneratedImages(hero_path=None, lifestyle_path=None)
            self.db.log_event(run_id, asin, "gen_images", EventStatus.ERROR, str(e))
        # Publish
        try:
            result = self.publisher.publish(product=product, copy=copy, images=images)
            self.db.log_event(run_id, asin, "publish", EventStatus.OK,
                              result.shopify_product_gid)
            self.db.insert_product(
                asin=asin,
                shopify_product_gid=result.shopify_product_gid,
                shopify_handle=result.shopify_handle,
                title=copy.title,
                run_id=run_id,
            )
            return True
        except ShopifyError as e:
            self.db.log_event(run_id, asin, "publish", EventStatus.ERROR, str(e))
            return False
        except Exception as e:
            self.db.log_event(run_id, asin, "publish", EventStatus.ERROR, repr(e))
            return False
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_orchestrator.py -v
```
Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add pipeline/orchestrator.py tests/test_orchestrator.py
git commit -m "feat(orchestrator): run loop with dedup, error isolation, status policy"
```

---

## Task 9: Scheduler (APScheduler wrapper)

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/scheduler.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_scheduler.py`

- [ ] **Step 1: Write failing test**

```python
from unittest.mock import MagicMock
import pytest
from scheduler import RunScheduler, _cron_to_trigger


def test_cron_to_trigger_parses_5_part():
    t = _cron_to_trigger("30 4 * * *")
    # cron trigger fields available as 'fields' list
    fields = {f.name: str(f) for f in t.fields}
    assert fields["minute"] == "30"
    assert fields["hour"] == "4"


def test_invalid_cron_raises():
    with pytest.raises(ValueError):
        _cron_to_trigger("not a cron")


def test_scheduler_starts_with_db_cron(tmp_db_path):
    from db import Database
    db = Database(tmp_db_path); db.init_schema()
    callback = MagicMock()
    s = RunScheduler(db=db, run_callback=callback)
    s.start()
    job = s.get_job()
    assert job is not None
    s.shutdown()


def test_reschedule_updates_db_and_job(tmp_db_path):
    from db import Database
    db = Database(tmp_db_path); db.init_schema()
    callback = MagicMock()
    s = RunScheduler(db=db, run_callback=callback)
    s.start()
    s.reschedule("15 5 * * *")
    assert db.get_settings().schedule_cron == "15 5 * * *"
    s.shutdown()
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_scheduler.py -v
```
Expected: `ModuleNotFoundError`.

- [ ] **Step 3: Create `scheduler.py`**

```python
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
        self.scheduler = BackgroundScheduler()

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
```

- [ ] **Step 4: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_scheduler.py -v
```
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add scheduler.py tests/test_scheduler.py
git commit -m "feat(scheduler): APScheduler wrapper with DB-backed cron"
```

---

## Task 10: FastAPI app + JSON API routes

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/app.py`
- Create: `/Users/apple/amazon-shopify-automation/routes/api.py`
- Create: `/Users/apple/amazon-shopify-automation/tests/test_api.py`

- [ ] **Step 1: Write failing test**

```python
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
    monkeypatch.setenv("SHOPIFY_ADMIN_TOKEN", "shpat_test")
    monkeypatch.setenv("APIFY_TOKEN", "apify_test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    # Don't chdir — app.py mounts static/ relative to cwd; keep pytest cwd (repo root).
    # Override DB and image paths to live under tmp_path so tests don't touch real files.
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data.db"))
    monkeypatch.setenv("STATIC_IMAGE_DIR", str(tmp_path / "imgs"))

    import importlib
    import app as app_mod
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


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
    """The endpoint launches the orchestrator on a thread and returns the
    run_id created by the orchestrator's own create_run call."""
    import app as app_mod
    from models import RunTrigger

    def fake_run(*, trigger):
        # Mimic real orchestrator: create a run row so _run_in_background sees it.
        rid = app_mod.db.create_run(trigger=trigger)
        # Don't finish it — let the test see active_run() succeed.
        return rid

    app_mod.orchestrator.run = fake_run
    r = client.post("/api/run", headers=_auth_header())
    assert r.status_code == 202
    assert isinstance(r.json()["run_id"], int)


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
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_api.py -v
```
Expected: `ModuleNotFoundError: No module named 'app'`.

- [ ] **Step 3: Create `routes/api.py`**

```python
from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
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
```

- [ ] **Step 4: Create `app.py`**

```python
from __future__ import annotations
import os
import threading
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from config import Settings
from db import Database
from models import RunTrigger
from scheduler import RunScheduler
from pipeline.apify_client import ApifyClient
from pipeline.openai_writer import OpenAIWriter
from pipeline.gemini_imager import GeminiImager
from pipeline.shopify_publisher import ShopifyPublisher
from pipeline.orchestrator import Orchestrator
from routes.api import build_router as build_api


def _build_settings() -> Settings:
    return Settings()  # reads .env


def _build_pipeline(settings: Settings, db: Database, image_dir: Path) -> Orchestrator:
    return Orchestrator(
        db=db,
        apify=ApifyClient(
            token=settings.apify_token,
            movers_actor=settings.apify_movers_actor,
            product_actor=settings.apify_product_actor,
        ),
        writer=OpenAIWriter(api_key=settings.openai_api_key,
                            model=settings.openai_model),
        imager=GeminiImager(api_key=settings.gemini_api_key,
                            model=settings.gemini_image_model,
                            output_dir=image_dir),
        publisher=ShopifyPublisher(
            store_domain=settings.shopify_store_domain,
            admin_token=settings.shopify_admin_token,
            api_version=settings.shopify_api_version,
            default_inventory=settings.default_inventory,
            markup_multiplier=settings.markup_multiplier(),
        ),
        products_per_run=settings.products_per_run,
        scrape_buffer=settings.scrape_buffer,
        source_url=settings.amazon_source_url,
    )


# ---- singletons ----
settings = _build_settings()
DB_PATH = Path(os.getenv("DB_PATH", "data/data.db"))
IMG_DIR = Path(os.getenv("STATIC_IMAGE_DIR", "static/images"))
IMG_DIR.mkdir(parents=True, exist_ok=True)

db = Database(DB_PATH)
db.init_schema()

orchestrator = _build_pipeline(settings, db, IMG_DIR)


def _run_in_background(*, trigger: RunTrigger) -> int:
    """Start a run on a worker thread, return the run_id as soon as the
    orchestrator has created the row."""
    import time
    threading.Thread(
        target=lambda: orchestrator.run(trigger=trigger),
        daemon=True,
    ).start()
    # Wait briefly for the orchestrator to create its run row, then return its id.
    for _ in range(100):  # up to ~1s
        ar = db.active_run()
        if ar:
            return ar.id
        time.sleep(0.01)
    raise RuntimeError("orchestrator failed to start a run within 1s")


scheduler = RunScheduler(
    db=db,
    run_callback=lambda: orchestrator.run(trigger=RunTrigger.SCHEDULED),
)
scheduler.start()


app = FastAPI(title="Amazon → Shopify Automation")
app.include_router(build_api(db, orchestrator, scheduler, settings, _run_in_background))
app.mount("/static", StaticFiles(directory="static"), name="static")
```

- [ ] **Step 5: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_api.py -v
```
Expected: 9 passed.

- [ ] **Step 6: Commit**

```bash
git add app.py routes/api.py tests/test_api.py
git commit -m "feat(api): FastAPI app with auth, schedule, run, and history endpoints"
```

---

## Task 11: HTMX dashboard

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/templates/base.html`
- Create: `/Users/apple/amazon-shopify-automation/templates/dashboard.html`
- Create: `/Users/apple/amazon-shopify-automation/templates/partials/status_strip.html`
- Create: `/Users/apple/amazon-shopify-automation/templates/partials/run_row.html`
- Create: `/Users/apple/amazon-shopify-automation/templates/partials/run_detail.html`
- Create: `/Users/apple/amazon-shopify-automation/routes/dashboard.py`
- Modify: `/Users/apple/amazon-shopify-automation/app.py` (mount dashboard router)
- Create: `/Users/apple/amazon-shopify-automation/tests/test_dashboard.py`

- [ ] **Step 1: Write failing test `tests/test_dashboard.py`**

```python
import base64, pytest
from fastapi.testclient import TestClient


def _auth(): return {"Authorization": "Basic " + base64.b64encode(b"admin:pw").decode()}


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Dashboard tests need to stay in the repo root so Jinja2 finds templates/."""
    monkeypatch.setenv("SHOPIFY_STORE_DOMAIN", "x.myshopify.com")
    monkeypatch.setenv("SHOPIFY_ADMIN_TOKEN", "x")
    monkeypatch.setenv("APIFY_TOKEN", "x")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("DASHBOARD_PASS", "pw")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data.db"))
    monkeypatch.setenv("STATIC_IMAGE_DIR", str(tmp_path / "imgs"))
    # Do NOT chdir — templates/ lives at the repo root where pytest is invoked.
    import importlib, app as app_mod
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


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
```

- [ ] **Step 2: Run test, verify it fails**

```bash
.venv/bin/pytest tests/test_dashboard.py -v
```
Expected: 3 failures (route not found or template missing).

- [ ] **Step 3: Create `templates/base.html`**

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Amazon → Shopify Automation</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://unpkg.com/htmx.org@2.0.3"></script>
</head>
<body class="bg-slate-50 text-slate-900">
  <main class="max-w-4xl mx-auto p-6">
    {% block content %}{% endblock %}
  </main>
</body>
</html>
```

- [ ] **Step 4: Create `templates/dashboard.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1 class="text-2xl font-bold mb-4">Amazon → Shopify Automation</h1>

<section id="status" hx-get="/partials/status" hx-trigger="load, every 5s" hx-swap="innerHTML">
  {% include "partials/status_strip.html" %}
</section>

<section class="my-6 p-4 bg-white border rounded">
  <h2 class="font-semibold mb-2">Schedule (daily)</h2>
  <form hx-put="/api/schedule" hx-ext="json-enc" hx-trigger="submit"
        hx-swap="none" class="flex gap-2 items-end">
    <label class="block">
      <span class="text-sm text-slate-600">Cron expression</span>
      <input name="schedule_cron" value="{{ schedule_cron }}"
             class="border rounded px-2 py-1 w-64" />
    </label>
    <button class="bg-slate-900 text-white px-3 py-1 rounded">Save</button>
  </form>
  <p class="text-xs text-slate-500 mt-2">5-field cron. Default <code>0 3 * * *</code> = 3:00 AM daily.</p>
</section>

<section class="my-6 p-4 bg-white border rounded">
  <button hx-post="/api/run" hx-swap="none"
          class="bg-emerald-600 text-white px-4 py-2 rounded">▶ Run Now</button>
</section>

<section class="my-6">
  <h2 class="font-semibold mb-2">Recent runs</h2>
  <div class="bg-white border rounded divide-y">
    {% for run in runs %}
      {% include "partials/run_row.html" %}
    {% else %}
      <div class="p-4 text-slate-500">No runs yet.</div>
    {% endfor %}
  </div>
</section>

<script>
  // Tiny shim so the cron form posts JSON to PUT /api/schedule
  document.body.addEventListener('htmx:configRequest', e => {
    if (e.detail.verb === 'put' && e.detail.path === '/api/schedule') {
      e.detail.headers['Content-Type'] = 'application/json';
      e.detail.parameters = JSON.stringify(e.detail.parameters);
    }
  });
</script>
{% endblock %}
```

- [ ] **Step 5: Create `templates/partials/status_strip.html`**

```html
<div class="flex items-center gap-4 p-3 bg-white border rounded">
  <span class="font-medium">Status:</span>
  {% if active_run %}
    <span class="text-amber-600">● Running run #{{ active_run.id }}</span>
  {% else %}
    <span class="text-emerald-600">● Idle</span>
  {% endif %}
  <span class="text-slate-500 ml-auto">
    Next run: {{ next_run or "not scheduled" }}
  </span>
</div>
```

- [ ] **Step 6: Create `templates/partials/run_row.html`**

```html
<div class="p-3 flex items-center gap-3 cursor-pointer"
     hx-get="/partials/runs/{{ run.id }}/detail" hx-target="#detail-{{ run.id }}" hx-swap="innerHTML">
  <span class="font-mono text-sm w-12">#{{ run.id }}</span>
  <span class="text-sm">{{ run.started_at.strftime('%Y-%m-%d %H:%M') if run.started_at else "" }}</span>
  <span class="ml-3 text-sm
    {% if run.status.value == 'completed' %}text-emerald-700
    {% elif run.status.value == 'partial' %}text-amber-700
    {% elif run.status.value == 'failed' %}text-rose-700
    {% else %}text-slate-700{% endif %}">{{ run.status.value }}</span>
  <span class="ml-3 text-sm text-slate-600">{{ run.products_imported }} imported</span>
  <span class="ml-auto text-xs text-slate-400">{{ run.trigger.value }}</span>
</div>
<div id="detail-{{ run.id }}" class="px-3 pb-3 text-sm text-slate-700"></div>
```

- [ ] **Step 7: Create `templates/partials/run_detail.html`**

```html
{% if run.error_message %}
  <div class="my-2 p-2 bg-rose-50 border border-rose-200 rounded text-rose-800">
    Error: {{ run.error_message }}
  </div>
{% endif %}
<table class="w-full text-xs">
  <thead><tr class="text-slate-500 text-left">
    <th>time</th><th>asin</th><th>step</th><th>status</th><th>message</th>
  </tr></thead>
  <tbody>
    {% for e in events %}
      <tr class="border-t">
        <td>{{ e.created_at.strftime('%H:%M:%S') if e.created_at else "" }}</td>
        <td>{{ e.asin or "" }}</td>
        <td>{{ e.step }}</td>
        <td class="{% if e.status.value == 'ok' %}text-emerald-700{% elif e.status.value == 'error' %}text-rose-700{% else %}text-amber-700{% endif %}">{{ e.status.value }}</td>
        <td class="truncate max-w-md">{{ e.message or "" }}</td>
      </tr>
    {% endfor %}
  </tbody>
</table>
```

- [ ] **Step 8: Create `routes/dashboard.py`**

```python
from __future__ import annotations
import secrets
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates


def build_router(db, scheduler, settings):
    r = APIRouter()
    templates = Jinja2Templates(directory="templates")
    security = HTTPBasic()

    def _verify(creds: HTTPBasicCredentials = Depends(security)):
        ok_user = secrets.compare_digest(creds.username, settings.dashboard_user)
        ok_pass = secrets.compare_digest(creds.password, settings.dashboard_pass)
        if not (ok_user and ok_pass):
            raise HTTPException(401, "auth required",
                                headers={"WWW-Authenticate": "Basic"})

    @r.get("/", response_class=HTMLResponse)
    def index(request: Request, _=Depends(_verify)):
        return templates.TemplateResponse("dashboard.html", {
            "request": request,
            "schedule_cron": db.get_settings().schedule_cron,
            "runs": db.recent_runs(30),
            "active_run": db.active_run(),
            "next_run": scheduler.next_run_iso(),
        })

    @r.get("/partials/status", response_class=HTMLResponse)
    def status_partial(request: Request, _=Depends(_verify)):
        return templates.TemplateResponse("partials/status_strip.html", {
            "request": request,
            "active_run": db.active_run(),
            "next_run": scheduler.next_run_iso(),
        })

    @r.get("/partials/runs/{run_id}/row", response_class=HTMLResponse)
    def run_row(run_id: int, request: Request, _=Depends(_verify)):
        run = db.get_run(run_id)
        if not run:
            raise HTTPException(404)
        return templates.TemplateResponse("partials/run_row.html",
                                          {"request": request, "run": run})

    @r.get("/partials/runs/{run_id}/detail", response_class=HTMLResponse)
    def run_detail(run_id: int, request: Request, _=Depends(_verify)):
        run = db.get_run(run_id)
        if not run:
            raise HTTPException(404)
        return templates.TemplateResponse("partials/run_detail.html", {
            "request": request, "run": run,
            "events": db.get_events_for_run(run_id),
        })

    return r
```

- [ ] **Step 9: Mount dashboard router in `app.py`**

Add the import at the top:
```python
from routes.dashboard import build_router as build_dashboard
```
After the existing `app.include_router(build_api(...))` add:
```python
app.include_router(build_dashboard(db, scheduler, settings))
```

- [ ] **Step 10: Run tests, verify they pass**

```bash
.venv/bin/pytest tests/test_dashboard.py -v
```
Expected: 3 passed.

- [ ] **Step 11: Run full suite**

```bash
.venv/bin/pytest -q
```
Expected: all tests pass.

- [ ] **Step 12: Commit**

```bash
git add templates routes/dashboard.py app.py tests/test_dashboard.py
git commit -m "feat(dashboard): HTMX UI for status, schedule, runs, and run detail"
```

---

## Task 12: Local smoke test

This task verifies the app actually boots and serves the dashboard. No real API calls — we just confirm wiring.

- [ ] **Step 1: Create a temporary `.env.smoke`** with placeholder keys

```
SHOPIFY_STORE_DOMAIN=smoke.myshopify.com
SHOPIFY_ADMIN_TOKEN=shpat_smoke
APIFY_TOKEN=apify_smoke
OPENAI_API_KEY=sk-smoke
GEMINI_API_KEY=g-smoke
DASHBOARD_PASS=smoke
PORT=8090
```

- [ ] **Step 2: Boot the app**

```bash
cd /Users/apple/amazon-shopify-automation
cp .env.smoke .env
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8090 &
sleep 2
```

- [ ] **Step 3: Hit health and root**

```bash
curl -s http://127.0.0.1:8090/api/health
curl -s -u admin:smoke http://127.0.0.1:8090/ | head -20
```

Expected:
- `{"ok":true}` from health
- HTML containing `Amazon → Shopify Automation` from root

- [ ] **Step 4: Stop the server**

```bash
pkill -f "uvicorn app:app" || true
```

- [ ] **Step 5: Restore env and commit nothing**

```bash
rm .env .env.smoke
```

No commit — this task is verification only.

---

## Task 13: VPS deployment artifacts

**Files:**
- Create: `/Users/apple/amazon-shopify-automation/deploy/amazon-shopify-automation.service`
- Create: `/Users/apple/amazon-shopify-automation/deploy/nginx.conf.example`
- Modify: `/Users/apple/amazon-shopify-automation/README.md` (add deploy section)

- [ ] **Step 1: Create systemd unit**

```ini
[Unit]
Description=Amazon → Shopify Automation
After=network.target

[Service]
Type=simple
User=apps
Group=apps
WorkingDirectory=/opt/amazon-shopify-automation
EnvironmentFile=/opt/amazon-shopify-automation/.env
ExecStart=/opt/amazon-shopify-automation/.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8090
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 2: Create nginx example**

```nginx
# /etc/nginx/sites-available/amazon-shopify-automation.conf
server {
    listen 80;
    server_name automation.example.com;   # replace

    location /static/ {
        alias /opt/amazon-shopify-automation/static/;
        expires 7d;
    }

    location / {
        proxy_pass http://127.0.0.1:8090;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

- [ ] **Step 3: Append deploy section to README**

```markdown
## Deploy to VPS (168.231.115.119)

1. `ssh root@168.231.115.119` and create user `apps` if missing.
2. `mkdir -p /opt/amazon-shopify-automation && chown apps:apps /opt/amazon-shopify-automation`
3. As `apps`: clone repo, copy `.env.example` → `.env`, fill in keys.
4. `make install`
5. `sudo cp deploy/amazon-shopify-automation.service /etc/systemd/system/`
6. `sudo systemctl daemon-reload && sudo systemctl enable --now amazon-shopify-automation`
7. `sudo cp deploy/nginx.conf.example /etc/nginx/sites-available/amazon-shopify-automation.conf`
   `sudo ln -s /etc/nginx/sites-available/amazon-shopify-automation.conf /etc/nginx/sites-enabled/`
   `sudo nginx -t && sudo systemctl reload nginx`
8. `sudo certbot --nginx -d automation.example.com` for HTTPS.
9. Updates: `make deploy` (runs `git pull && pip install && systemctl restart`).

Daily DB backup via cron:
```
0 2 * * * cd /opt/amazon-shopify-automation && make backup-db
```
```

- [ ] **Step 4: Commit**

```bash
git add deploy/ README.md
git commit -m "chore(deploy): systemd unit, nginx example, and deploy docs"
```

---

## Task 14: First real-world sanity run (manual)

This is **not automated** — it's the moment to verify against real Amazon, Apify, OpenAI, Gemini, and Shopify with one product, before turning on the daily schedule.

- [ ] **Step 1:** Create a Shopify development store or use a sandbox store, generate a Custom App access token with `write_products, write_inventory, write_files, read_publications, write_publications`. Put it in `.env`.

- [ ] **Step 2:** Sign up for Apify, get an API token. Try `junglee/amazon-bestsellers` and `junglee/amazon-product-scraper` on Apify console to confirm they return data for the Movers & Shakers URL. If not, swap `APIFY_MOVERS_ACTOR` / `APIFY_PRODUCT_ACTOR` in `.env` to actors that do (notes in spec §11: actor selection is the only TBD).

- [ ] **Step 3:** Temporarily set `PRODUCTS_PER_RUN=1` and `SCRAPE_BUFFER=3` in `.env`.

- [ ] **Step 4:** Start the app locally, log into the dashboard at `http://127.0.0.1:8090/`, click **Run Now**, watch the live timeline.

- [ ] **Step 5:** Verify in Shopify Admin that:
  - The product exists with rewritten copy (no duplicate Amazon text)
  - The hero image is shown as featured, lifestyle image is in the gallery
  - All Amazon variants exist with correct option axes and the marked-up prices
  - The product is published to the Online Store sales channel (visible on storefront)

- [ ] **Step 6:** Restore `PRODUCTS_PER_RUN=10` and `SCRAPE_BUFFER=30`. Deploy to VPS via Task 13 instructions. Set the schedule to `0 3 * * *` (or your preferred time) in the dashboard. You're live.

No code changes, no commit.

---

## End of plan

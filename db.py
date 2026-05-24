from __future__ import annotations
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Optional

from models import Run, Product, RunEvent, ScheduleSettings, RunStatus, RunTrigger, EventStatus

# DDL only — no INSERT here; seeding is done in init_schema() with a Python
# timestamp so _parse_dt() always sees ISO-format strings (YYYY-MM-DDTHH:MM:SS).
SCHEMA_DDL = """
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
CREATE TABLE IF NOT EXISTS settings_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  changed_keys TEXT NOT NULL,
  status TEXT NOT NULL,
  message TEXT,
  created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.utcnow().isoformat(timespec="seconds")


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(s) if s else None


class Database:
    def __init__(self, path: "Path | str"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        # WAL lets the web thread read while the pipeline/scheduler threads write;
        # busy_timeout makes a writer wait out a transient lock instead of raising
        # "database is locked" immediately under the app's multi-thread model.
        c.execute("PRAGMA journal_mode = WAL")
        c.execute("PRAGMA busy_timeout = 5000")
        return c

    def init_schema(self) -> None:
        with closing(self._conn()) as c, c:
            c.executescript(SCHEMA_DDL)
            # Seed settings row with a Python-generated ISO timestamp so
            # _parse_dt() can always parse it without format ambiguity.
            c.execute(
                "INSERT OR IGNORE INTO settings (id, schedule_cron, updated_at) VALUES (1, ?, ?)",
                ("0 3 * * *", _now()),
            )

    # --- runs ---
    def create_run(self, *, trigger: RunTrigger) -> int:
        with closing(self._conn()) as c, c:
            cur = c.execute(
                "INSERT INTO runs (started_at, status, trigger) VALUES (?, ?, ?)",
                (_now(), RunStatus.RUNNING.value, trigger.value),
            )
            return cur.lastrowid

    def finish_run(self, run_id: int, *, status: RunStatus,
                   products_imported: int = 0, error_message: Optional[str] = None) -> None:
        with closing(self._conn()) as c, c:
            c.execute(
                "UPDATE runs SET finished_at=?, status=?, products_imported=?, error_message=? WHERE id=?",
                (_now(), status.value, products_imported, error_message, run_id),
            )

    def get_run(self, run_id: int) -> Optional[Run]:
        with closing(self._conn()) as c, c:
            row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            return _row_to_run(row) if row else None

    def active_run(self) -> Optional[Run]:
        with closing(self._conn()) as c, c:
            row = c.execute(
                "SELECT * FROM runs WHERE status=? ORDER BY id DESC LIMIT 1",
                (RunStatus.RUNNING.value,),
            ).fetchone()
            return _row_to_run(row) if row else None

    def recent_runs(self, limit: int = 30) -> list[Run]:
        with closing(self._conn()) as c, c:
            rows = c.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,),
            ).fetchall()
            return [_row_to_run(r) for r in rows]

    # --- products ---
    def product_exists(self, asin: str) -> bool:
        with closing(self._conn()) as c, c:
            row = c.execute("SELECT 1 FROM products WHERE asin=?", (asin,)).fetchone()
            return row is not None

    def insert_product(self, *, asin: str, shopify_product_gid: str,
                       shopify_handle: Optional[str], title: Optional[str],
                       run_id: int) -> None:
        with closing(self._conn()) as c, c:
            c.execute(
                """INSERT INTO products
                    (asin, shopify_product_gid, shopify_handle, title, run_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                (asin, shopify_product_gid, shopify_handle, title, run_id, _now()),
            )

    # --- events ---
    def log_event(self, run_id: int, asin: Optional[str], step: str,
                  status: EventStatus, message: Optional[str] = None) -> None:
        with closing(self._conn()) as c, c:
            c.execute(
                """INSERT INTO run_events (run_id, asin, step, status, message, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                (run_id, asin, step, status.value, message, _now()),
            )

    def get_events_for_run(self, run_id: int) -> list[RunEvent]:
        with closing(self._conn()) as c, c:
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
    def get_settings(self) -> ScheduleSettings:
        with closing(self._conn()) as c, c:
            row = c.execute("SELECT * FROM settings WHERE id=1").fetchone()
            return ScheduleSettings(schedule_cron=row["schedule_cron"],
                                    updated_at=_parse_dt(row["updated_at"]))

    def update_schedule(self, cron: str) -> None:
        with closing(self._conn()) as c, c:
            c.execute(
                "UPDATE settings SET schedule_cron=?, updated_at=? WHERE id=1",
                (cron, _now()),
            )

    # --- settings audit ---
    def log_settings_change(self, *, changed_keys: list[str], status: str,
                            message: Optional[str] = None) -> None:
        with closing(self._conn()) as c, c:
            c.execute(
                "INSERT INTO settings_audit (changed_keys, status, message, created_at) VALUES (?, ?, ?, ?)",
                (",".join(changed_keys), status, message, _now()),
            )

    def recent_settings_changes(self, limit: int = 20) -> list[dict]:
        with closing(self._conn()) as c, c:
            rows = c.execute(
                "SELECT * FROM settings_audit ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]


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

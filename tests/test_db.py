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

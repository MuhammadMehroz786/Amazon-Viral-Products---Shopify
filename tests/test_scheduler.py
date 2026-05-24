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

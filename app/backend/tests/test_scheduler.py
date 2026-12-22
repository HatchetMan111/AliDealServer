from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from alideals.db import now_iso, utcnow
from alideals.scheduler import (
    JobBusy,
    JobNotFound,
    Scheduler,
    compute_next_run,
    preview_next_runs,
    validate_cron,
    validate_timezone,
)
from alideals.services.jobs import create_job, list_job_runs, update_job


def _create(db, **overrides):
    data = {
        "name": "Testjob",
        "job_type": "maintenance",
        "cron": "*/5 * * * *",
        "timezone": "Europe/Berlin",
        "enabled": True,
    }
    data.update(overrides)
    with db.connection() as conn:
        return create_job(conn, data)


def test_cron_validation_and_next_runs():
    assert validate_cron("*/5 * * * *")
    assert not validate_cron("60 * * * *")
    assert not validate_cron("")
    assert not validate_cron("quatsch")
    with pytest.raises(ValueError):
        compute_next_run("quatsch", "Europe/Berlin")
    assert validate_timezone("Europe/Berlin") == "Europe/Berlin"
    with pytest.raises(ValueError):
        validate_timezone("Mars/Olympus")

    base = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    assert compute_next_run("0 */6 * * *", "Europe/Berlin", base) == "2026-12-21T11:00:00Z"
    assert preview_next_runs("0 */6 * * *", "Europe/Berlin", 3, base) == [
        "2026-12-21T11:00:00Z",
        "2026-12-21T17:00:00Z",
        "2026-12-21T23:00:00Z",
    ]
    # Sommerzeit: 03:30 Ortszeit = 01:30 UTC (CEST)
    spring = datetime(2026, 3, 28, 12, 0, tzinfo=timezone.utc)
    assert compute_next_run("30 3 * * *", "Europe/Berlin", spring) == "2026-03-29T01:30:00Z"
    # Winterzeit: 03:30 Ortszeit = 02:30 UTC (CET)
    winter = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)
    assert compute_next_run("30 3 * * *", "Europe/Berlin", winter) == "2026-10-25T02:30:00Z"


def test_job_validation_and_update(db):
    with pytest.raises(ValueError):
        _create(db, cron="nope")
    with pytest.raises(ValueError):
        _create(db, timezone="Nowhere/City")
    with pytest.raises(ValueError):
        _create(db, job_type="unbekannt")
    job = _create(db, enabled=False)
    assert job["next_run_at"] is None
    with db.connection() as conn:
        updated = update_job(conn, job["id"], {"enabled": True, "cron": "0 4 * * *"})
    assert updated["next_run_at"] is not None
    assert len(updated["next_runs"]) == 3
    with db.connection() as conn:
        disabled = update_job(conn, job["id"], {"enabled": False})
    assert disabled["next_run_at"] is None


def test_manual_run_success_preserves_next_run(db):
    job = _create(db)
    original_next = job["next_run_at"]
    calls = []

    def handler(payload, row):
        calls.append((payload, row["id"]))
        return {"items": 3}

    scheduler = Scheduler(db, {"maintenance": handler}, enabled=False, jitter_seconds=0)
    run_id = scheduler.run_job(job["id"], "manual")
    assert calls == [({}, job["id"])]
    with db.connection() as conn:
        runs = list_job_runs(conn, job["id"])
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone()
    assert runs[0]["id"] == run_id
    assert runs[0]["status"] == "ok"
    assert runs[0]["stats"]["items"] == 3
    assert "duration_ms" in runs[0]["stats"]
    assert row["last_status"] == "ok"
    assert row["consecutive_failures"] == 0
    assert row["locked_at"] is None
    assert row["next_run_at"] == original_next


def test_due_run_failure_backoff_and_recovery(db):
    job = _create(db)
    with db.connection() as conn:
        conn.execute(
            "UPDATE jobs SET next_run_at=? WHERE id=?",
            ((utcnow() - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"), job["id"]),
        )
    state = {"fail": True}

    def handler(payload, row):
        if state["fail"]:
            raise RuntimeError("kaputt")
        return {"ok": True}

    scheduler = Scheduler(db, {"maintenance": handler}, enabled=True, jitter_seconds=0)
    run_ids = scheduler.run_due_jobs()
    assert len(run_ids) == 1
    with db.connection() as conn:
        runs = list_job_runs(conn, job["id"])
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone()
    assert runs[0]["status"] == "error"
    assert "kaputt" in runs[0]["error"]
    assert row["last_status"] == "error"
    assert row["consecutive_failures"] == 1
    assert row["locked_at"] is None
    normal_next = compute_next_run(job["cron"], job["timezone"], base=utcnow())
    # Backoff verschiebt den nächsten Lauf nach hinten (mindestens 60 s Zusatz).
    assert row["next_run_at"] > normal_next

    state["fail"] = False
    with db.connection() as conn:
        conn.execute(
            "UPDATE jobs SET next_run_at=? WHERE id=?",
            ((utcnow() - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"), job["id"]),
        )
    scheduler.run_due_jobs()
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone()
        runs = list_job_runs(conn, job["id"])
    assert runs[0]["status"] == "ok"
    assert row["consecutive_failures"] == 0
    assert row["last_status"] == "ok"
    assert row["next_run_at"] > now_iso()


def test_disabled_job_not_due_but_manual_works(db):
    job = _create(db, enabled=False)
    with db.connection() as conn:
        conn.execute(
            "UPDATE jobs SET next_run_at=? WHERE id=?",
            ((utcnow() - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"), job["id"]),
        )
    scheduler = Scheduler(db, {"maintenance": lambda p, j: {"ok": True}}, enabled=True, jitter_seconds=0)
    assert scheduler.run_due_jobs() == []
    run_id = scheduler.run_job(job["id"], "manual")
    assert run_id > 0


def test_job_busy_and_stale_lock(db):
    job = _create(db)
    scheduler = Scheduler(db, {"maintenance": lambda p, j: {"ok": True}}, enabled=False)
    with db.connection() as conn:
        conn.execute("UPDATE jobs SET locked_at=? WHERE id=?", (now_iso(), job["id"]))
    with pytest.raises(JobBusy):
        scheduler.run_job(job["id"], "manual")
    with db.connection() as conn:
        assert list_job_runs(conn, job["id"]) == []
        old = (utcnow() - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute("UPDATE jobs SET locked_at=? WHERE id=?", (old, job["id"]))
    run_id = scheduler.run_job(job["id"], "manual")
    assert run_id > 0
    with pytest.raises(JobNotFound):
        scheduler.run_job(999999, "manual")


def test_unknown_handler_marks_error(db):
    job = _create(db)
    scheduler = Scheduler(db, {}, enabled=False)
    scheduler.run_job(job["id"], "manual")
    with db.connection() as conn:
        runs = list_job_runs(conn, job["id"])
    assert runs[0]["status"] == "error"
    assert "Unbekannter Job-Typ" in runs[0]["error"]


def test_ensure_next_runs_clears_locks_and_fills_missing(db):
    job = _create(db)
    with db.connection() as conn:
        conn.execute(
            "UPDATE jobs SET next_run_at=NULL, locked_at='2026-01-01T00:00:00Z' WHERE id=?",
            (job["id"],),
        )
    scheduler = Scheduler(db, {"maintenance": lambda p, j: {}}, enabled=True)
    scheduler.ensure_next_runs()
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone()
    assert row["locked_at"] is None
    assert row["next_run_at"] is not None

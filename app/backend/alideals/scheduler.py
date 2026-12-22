"""Cron-Scheduler: persistente next_run_at, Backoff, Jitter, keine Überlappung."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

from .db import Database, now_iso, parse_dt, utcnow

logger = logging.getLogger("alideals.scheduler")


def validate_cron(expression: str) -> bool:
    if not isinstance(expression, str) or not expression.strip():
        return False
    return bool(croniter.is_valid(expression.strip()))


def validate_timezone(tz_name: str) -> str:
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"Unbekannte Zeitzone: {tz_name!r}") from None
    return tz_name


def compute_next_run(
    cron: str, tz_name: str = "Europe/Berlin", base: datetime | None = None
) -> str:
    if not validate_cron(cron):
        raise ValueError(f"Ungültiger Cron-Ausdruck: {cron!r}")
    tz = ZoneInfo(validate_timezone(tz_name))
    base_utc = base or utcnow()
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    base_local = base_utc.astimezone(tz)
    itr = croniter(cron.strip(), base_local)
    nxt = itr.get_next(datetime)
    if nxt.tzinfo is None:
        nxt = nxt.replace(tzinfo=tz)
    return nxt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def preview_next_runs(
    cron: str,
    tz_name: str = "Europe/Berlin",
    count: int = 3,
    base: datetime | None = None,
) -> list[str]:
    if not validate_cron(cron):
        raise ValueError(f"Ungültiger Cron-Ausdruck: {cron!r}")
    tz = ZoneInfo(validate_timezone(tz_name))
    base_utc = base or utcnow()
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    itr = croniter(cron.strip(), base_utc.astimezone(tz))
    runs: list[str] = []
    for _ in range(max(0, min(count, 10))):
        nxt = itr.get_next(datetime)
        if nxt.tzinfo is None:
            nxt = nxt.replace(tzinfo=tz)
        runs.append(nxt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return runs


class JobBusy(Exception):
    pass


class JobNotFound(Exception):
    pass


class Scheduler:
    def __init__(
        self,
        db: Database,
        handlers: dict[str, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]],
        enabled: bool = True,
        poll_seconds: float = 15.0,
        jitter_seconds: int = 15,
    ) -> None:
        self.db = db
        self.handlers = handlers
        self.enabled = enabled
        self.poll_seconds = poll_seconds
        self.jitter_seconds = jitter_seconds
        self._task: asyncio.Task[Any] | None = None
        self._stop_event: asyncio.Event | None = None

    def ensure_next_runs(self) -> None:
        now = utcnow()
        with self.db.connection() as conn:
            conn.execute("UPDATE jobs SET locked_at=NULL WHERE locked_at IS NOT NULL")
            rows = conn.execute(
                "SELECT * FROM jobs WHERE enabled=1 AND (next_run_at IS NULL OR next_run_at='')"
            ).fetchall()
            for row in rows:
                try:
                    nxt = compute_next_run(row["cron"], row["timezone"], base=now)
                except ValueError as exc:
                    conn.execute(
                        "UPDATE jobs SET last_status='error', last_error=?, updated_at=? WHERE id=?",
                        (str(exc), now_iso(), row["id"]),
                    )
                    continue
                conn.execute(
                    "UPDATE jobs SET next_run_at=?, updated_at=? WHERE id=?",
                    (nxt, now_iso(), row["id"]),
                )

    async def start(self) -> None:
        if not self.enabled or self._task is not None:
            return
        self.ensure_next_runs()
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="alideals-scheduler")
        logger.info("Scheduler gestartet")

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if self._stop_event is not None:
            self._stop_event.set()
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("Scheduler-Shutdown fehlgeschlagen")

    async def _loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await asyncio.to_thread(self.run_due_jobs)
            except Exception:
                logger.exception("Scheduler-Schleife fehlgeschlagen")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_seconds)
            except asyncio.TimeoutError:
                pass

    def run_due_jobs(self) -> list[int]:
        now = now_iso()
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE enabled=1 AND next_run_at IS NOT NULL "
                "AND next_run_at <= ? ORDER BY next_run_at",
                (now,),
            ).fetchall()
        run_ids: list[int] = []
        for row in rows:
            try:
                run_ids.append(self.run_job(int(row["id"]), trigger="cron"))
            except JobBusy:
                continue
            except Exception:
                logger.exception("Job %s konnte nicht gestartet werden", row["id"])
        return run_ids

    def run_job(self, job_id: int, trigger: str = "manual") -> int:
        now = utcnow()
        now_text = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        stale = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise JobNotFound(f"Job {job_id} nicht gefunden")
            claim = conn.execute(
                "UPDATE jobs SET locked_at=?, last_status='running', updated_at=? "
                "WHERE id=? AND (locked_at IS NULL OR locked_at < ?)",
                (now_text, now_text, job_id, stale),
            )
            if claim.rowcount == 0:
                raise JobBusy("Job läuft bereits")
            cur = conn.execute(
                "INSERT INTO job_runs(job_id, started_at, status, trigger) VALUES(?, ?, 'running', ?)",
                (job_id, now_text, trigger),
            )
            run_id = int(cur.lastrowid)

        job = dict(row)
        status = "error"
        stats: dict[str, Any] = {}
        error: str | None = None
        started = now
        try:
            payload = json.loads(job.get("payload_json") or "{}")
            handler = self.handlers.get(job["job_type"])
            if handler is None:
                raise RuntimeError(f"Unbekannter Job-Typ: {job['job_type']}")
            stats = handler(payload, job) or {}
            if not isinstance(stats, dict):
                stats = {"result": stats}
            status = "ok"
        except Exception as exc:  # Job-Fehler werden gespeichert, nicht geworfen
            error = f"{type(exc).__name__}: {exc}"[:2000]
            logger.warning("Job %s (%s) fehlgeschlagen: %s", job_id, job["job_type"], error)

        finished = utcnow()
        duration_ms = int((finished - started).total_seconds() * 1000)
        stats = dict(stats)
        stats.setdefault("duration_ms", duration_ms)

        with self.db.connection() as conn:
            conn.execute(
                "UPDATE job_runs SET finished_at=?, status=?, stats_json=?, error=? WHERE id=?",
                (
                    finished.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    status,
                    json.dumps(stats, ensure_ascii=False),
                    error,
                    run_id,
                ),
            )
            current = conn.execute(
                "SELECT consecutive_failures, cron, timezone FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            failures = int(current["consecutive_failures"] or 0)
            if status == "ok":
                failures = 0
            else:
                failures += 1

            if trigger == "cron":
                try:
                    nxt = compute_next_run(current["cron"], current["timezone"], base=finished)
                except ValueError:
                    nxt = None
                if nxt and status == "ok" and self.jitter_seconds > 0:
                    nxt_dt = parse_dt(nxt)
                    if nxt_dt:
                        nxt_dt += timedelta(seconds=random.randint(0, self.jitter_seconds))
                        nxt = nxt_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                if nxt and status == "error" and failures <= 6:
                    backoff = min(3600, 60 * (2 ** max(0, failures - 1)))
                    nxt_dt = parse_dt(nxt)
                    if nxt_dt:
                        nxt_dt += timedelta(seconds=backoff)
                        nxt = nxt_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                conn.execute(
                    "UPDATE jobs SET locked_at=NULL, last_run_at=?, next_run_at=?, "
                    "consecutive_failures=?, last_status=?, last_error=?, updated_at=? WHERE id=?",
                    (
                        finished.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        nxt,
                        failures,
                        status,
                        error,
                        now_iso(),
                        job_id,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET locked_at=NULL, last_run_at=?, consecutive_failures=?, "
                    "last_status=?, last_error=?, updated_at=? WHERE id=?",
                    (
                        finished.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        failures,
                        status,
                        error,
                        now_iso(),
                        job_id,
                    ),
                )
        return run_id

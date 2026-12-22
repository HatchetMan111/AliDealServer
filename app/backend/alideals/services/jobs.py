"""Job-CRUD und Validierung."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..db import now_iso
from ..scheduler import compute_next_run, preview_next_runs, validate_cron, validate_timezone

JOB_TYPES = {"watchlist", "deal_scan", "capture_refresh", "maintenance"}


def _parse_payload(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        raise ValueError("payload muss gültiges JSON sein") from None
    if not isinstance(value, dict):
        raise ValueError("payload muss ein JSON-Objekt sein")
    return value


def validate_job_fields(data: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not partial or "name" in data:
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Name fehlt")
        out["name"] = name[:120]
    if not partial or "job_type" in data:
        job_type = str(data.get("job_type") or "").strip()
        if job_type not in JOB_TYPES:
            raise ValueError(f"Unbekannter Job-Typ: {job_type!r}")
        out["job_type"] = job_type
    if not partial or "cron" in data:
        cron = str(data.get("cron") or "").strip()
        if not validate_cron(cron):
            raise ValueError(f"Ungültiger Cron-Ausdruck: {cron!r} (5 Felder, z. B. '0 */6 * * *')")
        out["cron"] = cron
    if not partial or "timezone" in data:
        tz = str(data.get("timezone") or "Europe/Berlin").strip()
        out["timezone"] = validate_timezone(tz)
    if not partial or "payload" in data:
        out["payload"] = _parse_payload(data.get("payload", {}))
    if "enabled" in data or not partial:
        out["enabled"] = 1 if data.get("enabled", True) else 0
    return out


def serialize_job(row: dict[str, Any], include_preview: bool = True) -> dict[str, Any]:
    job = dict(row)
    try:
        job["payload"] = json.loads(job.pop("payload_json", None) or "{}")
    except ValueError:
        job["payload"] = {}
    job["enabled"] = bool(job.get("enabled"))
    if include_preview:
        try:
            job["next_runs"] = preview_next_runs(job["cron"], job["timezone"], count=3)
        except ValueError:
            job["next_runs"] = []
    return job


def create_job(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
    fields = validate_job_fields(data)
    now = now_iso()
    next_run = (
        compute_next_run(fields["cron"], fields["timezone"]) if fields["enabled"] else None
    )
    cur = conn.execute(
        """INSERT INTO jobs(name, job_type, cron, timezone, payload_json, enabled,
               next_run_at, created_at, updated_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            fields["name"],
            fields["job_type"],
            fields["cron"],
            fields["timezone"],
            json.dumps(fields["payload"], ensure_ascii=False),
            fields["enabled"],
            next_run,
            now,
            now,
        ),
    )
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (cur.lastrowid,)).fetchone()
    return serialize_job(dict(row))


def update_job(conn: sqlite3.Connection, job_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        return None
    fields = validate_job_fields(data, partial=True)
    updates: list[str] = []
    params: list[Any] = []
    if "name" in fields:
        updates.append("name=?")
        params.append(fields["name"])
    if "job_type" in fields:
        updates.append("job_type=?")
        params.append(fields["job_type"])
    if "cron" in fields:
        updates.append("cron=?")
        params.append(fields["cron"])
    if "timezone" in fields:
        updates.append("timezone=?")
        params.append(fields["timezone"])
    if "payload" in fields:
        updates.append("payload_json=?")
        params.append(json.dumps(fields["payload"], ensure_ascii=False))
    if "enabled" in fields:
        updates.append("enabled=?")
        params.append(fields["enabled"])

    cron = fields.get("cron", row["cron"])
    tz = fields.get("timezone", row["timezone"])
    enabled = fields.get("enabled", row["enabled"])
    if "cron" in fields or "timezone" in fields or "enabled" in fields:
        updates.append("next_run_at=?")
        params.append(compute_next_run(cron, tz) if enabled else None)
    updates.append("updated_at=?")
    params.append(now_iso())
    params.append(job_id)
    conn.execute(f"UPDATE jobs SET {', '.join(updates)} WHERE id=?", tuple(params))
    updated = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return serialize_job(dict(updated))


def list_job_runs(conn: sqlite3.Connection, job_id: int, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM job_runs WHERE job_id=? ORDER BY id DESC LIMIT ?",
        (job_id, max(1, min(limit, 100))),
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["stats"] = json.loads(item.pop("stats_json", None) or "{}")
        except ValueError:
            item["stats"] = {}
        result.append(item)
    return result

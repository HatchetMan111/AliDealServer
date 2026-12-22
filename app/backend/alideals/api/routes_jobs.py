"""Cron-Jobs und gespeicherte Deal-Suchregeln."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import now_iso
from ..services.jobs import (
    JOB_TYPES,
    create_job,
    list_job_runs,
    serialize_job,
    update_job,
)
from .deps import AppState, get_state, require_user

router = APIRouter(prefix="/api", tags=["jobs"], dependencies=[Depends(require_user)])


class JobIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    job_type: str
    cron: str
    timezone: str = "Europe/Berlin"
    payload: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class JobPatch(BaseModel):
    name: Optional[str] = None
    job_type: Optional[str] = None
    cron: Optional[str] = None
    timezone: Optional[str] = None
    payload: Optional[dict[str, Any]] = None
    enabled: Optional[bool] = None


@router.get("/jobs")
def jobs_list(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()
    return {"items": [serialize_job(dict(row)) for row in rows]}


@router.get("/jobs/types")
def jobs_types() -> dict[str, Any]:
    return {
        "types": [
            {"id": "watchlist", "label": "Watchlist prüfen", "needs_api": False},
            {"id": "deal_scan", "label": "Deal-Suche ausführen", "needs_api": True},
            {"id": "capture_refresh", "label": "Capture-Preise aktualisieren", "needs_api": True},
            {"id": "maintenance", "label": "Wartung (Ablauf & Historie)", "needs_api": False},
        ]
    }


@router.post("/jobs")
def job_create(data: JobIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        with state.db.connection() as conn:
            job = create_job(conn, data.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return job


@router.get("/jobs/{job_id}")
def job_detail(job_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Job nicht gefunden")
        runs = list_job_runs(conn, job_id)
    return {"job": serialize_job(dict(row)), "runs": runs}


@router.patch("/jobs/{job_id}")
def job_patch(
    job_id: int, data: JobPatch, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    payload = data.model_dump(exclude_unset=True)
    if "enabled" in payload and payload["enabled"] is not None:
        payload["enabled"] = bool(payload["enabled"])
    try:
        with state.db.connection() as conn:
            job = update_job(conn, job_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if job is None:
        raise HTTPException(status_code=404, detail="Job nicht gefunden")
    return job


@router.delete("/jobs/{job_id}")
def job_delete(job_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job nicht gefunden")
        conn.execute("UPDATE search_rules SET job_id=NULL WHERE job_id=?", (job_id,))
    return {"ok": True}


@router.post("/jobs/{job_id}/run")
async def job_run(job_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Job nicht gefunden")
        if row["locked_at"]:
            raise HTTPException(status_code=409, detail="Job läuft bereits")
    task = asyncio.create_task(asyncio.to_thread(state.scheduler.run_job, job_id, "manual"))
    state.background_tasks.add(task)
    task.add_done_callback(state.background_tasks.discard)
    return {"started": True, "job_id": job_id}


@router.get("/jobs/{job_id}/runs")
def job_runs(
    job_id: int,
    limit: int = 20,
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    with state.db.connection() as conn:
        row = conn.execute("SELECT id FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Job nicht gefunden")
        runs = list_job_runs(conn, job_id, limit=limit)
    return {"items": runs}


class SearchRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    keywords: str = Field(min_length=1, max_length=300)
    category: Optional[str] = None
    filters: dict[str, Any] = Field(default_factory=dict)
    cron: str = "0 */6 * * *"
    enabled: bool = False
    notify: bool = True


class SearchRulePatch(BaseModel):
    name: Optional[str] = None
    keywords: Optional[str] = None
    category: Optional[str] = None
    filters: Optional[dict[str, Any]] = None
    cron: Optional[str] = None
    enabled: Optional[bool] = None
    notify: Optional[bool] = None


def _rule_with_job(conn: sqlite3.Connection, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    rule = dict(row)
    try:
        rule["filters"] = json.loads(rule.pop("filters_json", None) or "{}")
    except ValueError:
        rule["filters"] = {}
    rule["enabled"] = bool(rule.get("enabled"))
    rule["notify"] = bool(rule.get("notify"))
    job = None
    if rule.get("job_id"):
        job_row = conn.execute("SELECT * FROM jobs WHERE id=?", (rule["job_id"],)).fetchone()
        if job_row is not None:
            job = serialize_job(dict(job_row))
    rule["job"] = job
    return rule


@router.get("/search-rules")
def search_rules(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        rows = conn.execute("SELECT * FROM search_rules ORDER BY id").fetchall()
        items = [_rule_with_job(conn, row) for row in rows]
    return {"items": items}


@router.post("/search-rules")
def search_rule_create(data: SearchRuleIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    if data.category and data.category not in state.engine().categories:
        raise HTTPException(status_code=400, detail="Unbekannte Warenart")
    now = now_iso()
    try:
        with state.db.connection() as conn:
            cur = conn.execute(
                """INSERT INTO search_rules(name, keywords, category, filters_json, cron,
                       enabled, notify, created_at, updated_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    data.name.strip(),
                    data.keywords.strip(),
                    data.category,
                    json.dumps(data.filters, ensure_ascii=False),
                    data.cron.strip(),
                    data.enabled,
                    1 if data.notify else 0,
                    now,
                    now,
                ),
            )
            rule_id = int(cur.lastrowid)
            job = create_job(
                conn,
                {
                    "name": f"Deal-Scan: {data.name.strip()}",
                    "job_type": "deal_scan",
                    "cron": data.cron.strip(),
                    "timezone": "Europe/Berlin",
                    "payload": {"search_rule_id": rule_id},
                    "enabled": data.enabled,
                },
            )
            conn.execute(
                "UPDATE search_rules SET job_id=? WHERE id=?", (job["id"], rule_id)
            )
            row = conn.execute("SELECT * FROM search_rules WHERE id=?", (rule_id,)).fetchone()
            result = _rule_with_job(conn, row)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return result


@router.patch("/search-rules/{rule_id}")
def search_rule_patch(
    rule_id: int, data: SearchRulePatch, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    changes = data.model_dump(exclude_unset=True)
    if "category" in changes and changes["category"]:
        if changes["category"] not in state.engine().categories:
            raise HTTPException(status_code=400, detail="Unbekannte Warenart")
    try:
        with state.db.connection() as conn:
            row = conn.execute("SELECT * FROM search_rules WHERE id=?", (rule_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Suchregel nicht gefunden")
            updates: list[str] = []
            params: list[Any] = []
            for key in ("name", "keywords", "category", "cron"):
                if key in changes:
                    updates.append(f"{key}=?")
                    params.append(changes[key].strip() if isinstance(changes[key], str) else changes[key])
            if "filters" in changes:
                updates.append("filters_json=?")
                params.append(json.dumps(changes["filters"] or {}, ensure_ascii=False))
            if "enabled" in changes:
                updates.append("enabled=?")
                params.append(1 if changes["enabled"] else 0)
            if "notify" in changes:
                updates.append("notify=?")
                params.append(1 if changes["notify"] else 0)
            if updates:
                updates.append("updated_at=?")
                params.append(now_iso())
                params.append(rule_id)
                conn.execute(
                    f"UPDATE search_rules SET {', '.join(updates)} WHERE id=?", tuple(params)
                )
            row = conn.execute("SELECT * FROM search_rules WHERE id=?", (rule_id,)).fetchone()
            job_id = row["job_id"]
            if job_id:
                job_changes: dict[str, Any] = {
                    "name": f"Deal-Scan: {row['name']}",
                    "cron": row["cron"],
                    "enabled": bool(row["enabled"]),
                    "payload": {"search_rule_id": rule_id},
                }
                update_job(conn, int(job_id), job_changes)
            else:
                job = create_job(
                    conn,
                    {
                        "name": f"Deal-Scan: {row['name']}",
                        "job_type": "deal_scan",
                        "cron": row["cron"],
                        "timezone": "Europe/Berlin",
                        "payload": {"search_rule_id": rule_id},
                        "enabled": bool(row["enabled"]),
                    },
                )
                conn.execute(
                    "UPDATE search_rules SET job_id=? WHERE id=?", (job["id"], rule_id)
                )
                row = conn.execute("SELECT * FROM search_rules WHERE id=?", (rule_id,)).fetchone()
            result = _rule_with_job(conn, row)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return result


@router.delete("/search-rules/{rule_id}")
def search_rule_delete(rule_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        row = conn.execute("SELECT * FROM search_rules WHERE id=?", (rule_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Suchregel nicht gefunden")
        if row["job_id"]:
            conn.execute("DELETE FROM jobs WHERE id=?", (row["job_id"],))
        conn.execute("DELETE FROM search_rules WHERE id=?", (rule_id,))
    return {"ok": True}

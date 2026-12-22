"""Erstbefüllung: Zollregeln, Standard-Jobs und Einstellungen."""

from __future__ import annotations

import sqlite3

from ..db import now_iso
from ..duty.rules import ensure_duty_seed


def seed_database(conn: sqlite3.Connection) -> None:
    ensure_duty_seed(conn)

    defaults = {
        "duty_country": "DE",
        "api_configured": False,
        "api_region": "de",
        "api_currency": "EUR",
        "extension_capture_url": "/api/v1/capture",
    }
    for key, value in defaults.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value, updated_at) VALUES(?, ?, ?)",
            (key, _json(value), now_iso()),
        )

    count = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
    if not count:
        conn.execute(
            """INSERT INTO jobs(name, job_type, cron, timezone, payload_json, enabled,
                   created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, 0, ?, ?)""",
            (
                "Watchlist prüfen",
                "watchlist",
                "15 * * * *",
                "Europe/Berlin",
                "{}",
                now_iso(),
                now_iso(),
            ),
        )
        conn.execute(
            """INSERT INTO jobs(name, job_type, cron, timezone, payload_json, enabled,
                   created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                "Wartung (Ablauf & Historie)",
                "maintenance",
                "30 3 * * *",
                "Europe/Berlin",
                "{}",
                now_iso(),
                now_iso(),
            ),
        )
        conn.execute(
            """INSERT INTO jobs(name, job_type, cron, timezone, payload_json, enabled,
                   created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, 0, ?, ?)""",
            (
                "Capture-Preise per API aktualisieren",
                "capture_refresh",
                "45 */6 * * *",
                "Europe/Berlin",
                "{}",
                now_iso(),
                now_iso(),
            ),
        )
        conn.execute(
            "UPDATE jobs SET next_run_at=NULL, updated_at=?",
            (now_iso(),),
        )
        conn.execute(
            """INSERT INTO search_rules(name, keywords, cron, enabled, notify, created_at, updated_at)
               VALUES(?, ?, ?, 0, 1, ?, ?)""",
            (
                "Beispiel: USB-C Zubehör",
                "usb c kabel",
                "0 */12 * * *",
                now_iso(),
                now_iso(),
            ),
        )


def _json(value: object) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)

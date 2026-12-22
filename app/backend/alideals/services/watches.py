"""Watchlist und Preisalarme."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from ..db import Database, now_iso, parse_dt, utcnow
from ..duty.engine import DutyEngine
from ..notify import dispatch_alert
from ..sources.aliexpress_api import AliExpressClient, ApiError
from .catalog import upsert_product_with_offer
from .deals import product_payload


def add_watch(
    conn: sqlite3.Connection,
    product_id: int,
    *,
    target_landed_cost: float | None = None,
    notify_drop_pct: float = 5.0,
    all_time_low: bool = True,
    note: str | None = None,
) -> dict[str, Any]:
    product = conn.execute("SELECT id FROM products WHERE id=?", (product_id,)).fetchone()
    if product is None:
        raise ValueError("Produkt nicht gefunden")
    if target_landed_cost is not None and float(target_landed_cost) < 0:
        raise ValueError("Zielpreis darf nicht negativ sein")
    now = now_iso()
    conn.execute(
        """INSERT INTO watch_items(product_id, target_landed_cost, notify_drop_pct,
               all_time_low, enabled, note, created_at, updated_at)
           VALUES(?, ?, ?, ?, 1, ?, ?, ?)
           ON CONFLICT(product_id) DO UPDATE SET
               target_landed_cost=excluded.target_landed_cost,
               notify_drop_pct=excluded.notify_drop_pct,
               all_time_low=excluded.all_time_low,
               note=excluded.note,
               updated_at=excluded.updated_at""",
        (
            product_id,
            target_landed_cost,
            max(0.0, float(notify_drop_pct)),
            1 if all_time_low else 0,
            note,
            now,
            now,
        ),
    )
    row = conn.execute("SELECT * FROM watch_items WHERE product_id=?", (product_id,)).fetchone()
    return dict(row)


def check_watchlist(
    db: Database,
    engine: DutyEngine,
    api_client: AliExpressClient | None,
    payload: dict[str, Any],
    secret_key: bytes | None = None,
    job_id: int | None = None,
) -> dict[str, Any]:
    with db.connection() as conn:
        watch_rows = conn.execute(
            """SELECT w.*, p.item_id, p.title, p.category, p.warehouse AS product_warehouse
               FROM watch_items w JOIN products p ON p.id = w.product_id
               WHERE w.enabled=1 ORDER BY w.id"""
        ).fetchall()
    watches = [dict(row) for row in watch_rows]
    if not watches:
        return {"checked": 0, "refreshed": 0, "alerts": 0, "note": "Keine aktiven Watchlist-Einträge."}

    refreshed = 0
    errors: list[str] = []
    api_skipped = api_client is None
    if api_client is not None:
        ids = [w["item_id"] for w in watches if str(w["item_id"]).isdigit()]
        for start in range(0, len(ids), 10):
            batch = ids[start : start + 10]
            try:
                fetched = api_client.product_details(batch)
            except ApiError as exc:
                errors.append(str(exc))
                continue
            for item in fetched:
                try:
                    with db.connection() as conn:
                        upsert_product_with_offer(conn, engine, item, source="api")
                    refreshed += 1
                except Exception as exc:
                    errors.append(f"{item.get('item_id', '?')}: {exc}")

    alerts_sent = 0
    for watch in watches:
        with db.connection() as conn:
            product_row = conn.execute(
                "SELECT * FROM products WHERE id=?", (watch["product_id"],)
            ).fetchone()
        if product_row is None:
            continue
        product = dict(product_row)
        summary = product_payload(db, engine, product, include_history=True, history_limit=30)
        offer = summary["offer"]
        calc = summary["calculation"]
        if offer is None or calc is None:
            continue
        landed = float(calc["totals"]["landed_cost"])
        score = summary["score"] or {}
        target = watch.get("target_landed_cost")
        reasons: list[str] = []
        if target is not None and landed <= float(target):
            last_alert_landed = watch.get("last_alert_landed")
            if last_alert_landed is None or float(last_alert_landed) > float(target):
                reasons.append(f"Zielpreis erreicht (Ziel {float(target):.2f} €)")
        drop_pct = float(watch.get("notify_drop_pct") or 0)
        if drop_pct > 0 and float(score.get("price_drop_pct") or 0) >= drop_pct:
            reasons.append(f"Preis {float(score['price_drop_pct']):.1f} % gefallen")
        if watch.get("all_time_low") and score.get("is_all_time_low"):
            last_alert_at = parse_dt(watch.get("last_alert_at"))
            last_landed = watch.get("last_alert_landed")
            fresh = last_alert_at is None or utcnow() - last_alert_at > timedelta(hours=24)
            lower = last_landed is None or landed < float(last_landed) - 0.005
            if fresh or lower:
                reasons.append("neuer Tiefstpreis")
        if not reasons:
            continue

        title = f"AliDeals: Preisalarm – {product['title'][:80]}"
        lines = [
            f"Gesamtkosten: {landed:.2f} € (Warenwert {calc['totals']['goods']:.2f} €, "
            f"Versand {calc['totals']['shipping']:.2f} €, Zoll {calc['totals']['duty']:.2f} €, "
            f"Bearbeitung {calc['totals']['handling']:.2f} €, MwSt. offen {calc['totals']['vat_due']:.2f} €)",
            "Gründe: " + "; ".join(reasons),
        ]
        if offer.get("url"):
            lines.append(str(offer["url"]))
        if secret_key:
            dispatch_alert(
                db,
                secret_key,
                title,
                "\n".join(lines),
                alert_type="watch",
                product_id=watch["product_id"],
                job_id=job_id,
            )
        else:
            with db.connection() as conn:
                conn.execute(
                    "INSERT INTO alerts(product_id, job_id, alert_type, title, body, created_at) "
                    "VALUES(?, ?, 'watch', ?, ?, ?)",
                    (watch["product_id"], job_id, title, "\n".join(lines), now_iso()),
                )
        with db.connection() as conn:
            conn.execute(
                "UPDATE watch_items SET last_alert_at=?, last_alert_landed=?, updated_at=? WHERE id=?",
                (now_iso(), landed, now_iso(), watch["id"]),
            )
        alerts_sent += 1

    return {
        "checked": len(watches),
        "refreshed": refreshed,
        "alerts": alerts_sent,
        "api_skipped": api_skipped,
        "note": "AliExpress-API nicht konfiguriert – nur lokale Daten geprüft." if api_skipped else None,
        "errors": errors[:10],
    }

"""Deal-Suche, Preis-Score, Produktlisten und Alternativen-Finder."""

from __future__ import annotations

import json
import math
import statistics
import sqlite3
from typing import Any

from ..db import Database, now_iso
from ..duty.engine import DutyEngine
from ..notify import dispatch_alert
from ..sources.aliexpress_api import AliExpressClient, ApiError, ApiNotConfigured
from .catalog import calculate_single_item, upsert_product_with_offer
from .matching import similarity, tokenize


def offer_calculation(engine: DutyEngine, product: dict[str, Any], offer: dict[str, Any]) -> dict[str, Any]:
    return calculate_single_item(
        engine,
        price=float(offer["price"]),
        shipping=float(offer["shipping"]),
        coins_discount=float(offer["coins_discount"]),
        coupon_discount=float(offer["coupon_discount"]),
        category=product["category"],
        warehouse=offer["warehouse"],
        vat_included=bool(offer["vat_included"]),
        title=product["title"],
    )


def best_offer(
    conn: sqlite3.Connection, engine: DutyEngine, product: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    rows = conn.execute(
        "SELECT * FROM offers WHERE product_id=? ORDER BY id", (product["id"],)
    ).fetchall()
    best: tuple[dict[str, Any] | None, dict[str, Any] | None] = (None, None)
    best_landed = math.inf
    for row in rows:
        offer = dict(row)
        calc = offer_calculation(engine, product, offer)
        landed = float(calc["totals"]["landed_cost"])
        if landed < best_landed:
            best_landed = landed
            best = (offer, calc)
    return best


def score_deal(
    conn: sqlite3.Connection,
    product: dict[str, Any],
    offer: dict[str, Any],
    calculation: dict[str, Any],
) -> dict[str, Any]:
    current = float(calculation["totals"]["landed_cost"])
    prior_rows = conn.execute(
        "SELECT landed_cost FROM price_snapshots WHERE product_id=? AND observed_at < ? "
        "AND landed_cost IS NOT NULL ORDER BY observed_at",
        (product["id"], offer["observed_at"]),
    ).fetchall()
    prior = [float(row["landed_cost"]) for row in prior_rows if row["landed_cost"] is not None]
    reasons: list[str] = []
    score = 0.0

    price_drop_pct = 0.0
    median = statistics.median(prior) if len(prior) >= 2 else None
    if median and median > 0:
        price_drop_pct = max(0.0, (median - current) / median * 100.0)
        if len(prior) >= 2:
            score += min(55.0, price_drop_pct * 2.2)
            if price_drop_pct >= 1:
                reasons.append(f"{price_drop_pct:.1f} % unter historischem Median")
        else:
            score += min(15.0, price_drop_pct)
    elif prior:
        price_drop_pct = max(0.0, (prior[0] - current) / prior[0] * 100.0) if prior[0] > 0 else 0.0

    is_all_time_low = bool(prior) and current <= min(prior) + 0.0001
    if is_all_time_low:
        reasons.append("aktueller Tiefstpreis")

    rating = offer.get("rating")
    if rating is not None:
        score += max(0.0, min(10.0, float(rating) / 5.0 * 10.0))
        if float(rating) >= 4.5:
            reasons.append("gute Verkäuferbewertung")

    orders = offer.get("orders")
    if orders:
        score += min(10.0, math.log10(max(1, int(orders)) + 1) / 5.0 * 10.0)
        if int(orders) >= 500:
            reasons.append("viele Bestellungen")
    else:
        score += 2.0

    if offer["warehouse"] == "EU":
        score += 8.0
        reasons.append("EU-Lager (kein Einfuhrzoll)")
    if offer.get("vat_included"):
        score += 4.0
    if calculation.get("regime") == "low":
        score += 3.0

    price = float(offer["price"])
    if price > 0:
        discount_pct = (float(offer["coins_discount"]) + float(offer["coupon_discount"])) / price * 100.0
        if discount_pct > 0:
            score += min(10.0, discount_pct)
            reasons.append(f"{discount_pct:.1f} % Coin-/Coupon-Rabatt")
    if offer.get("original_price") and price > 0 and float(offer["original_price"]) > price:
        # UVP nur als nachrangiger Hinweis, nicht als Hauptscore.
        uvp_pct = (float(offer["original_price"]) - price) / float(offer["original_price"]) * 100.0
        if uvp_pct >= 30:
            score += min(4.0, uvp_pct / 25.0)

    score = round(max(0.0, min(100.0, score)), 1)
    if len(prior) >= 3 and rating is not None:
        confidence = "hoch"
    elif prior:
        confidence = "mittel"
    else:
        confidence = "niedrig"
    return {
        "score": score,
        "confidence": confidence,
        "price_drop_pct": round(price_drop_pct, 1),
        "is_all_time_low": is_all_time_low,
        "reasons": reasons,
    }


def product_payload(
    db: Database,
    engine: DutyEngine,
    product: dict[str, Any],
    *,
    include_history: bool = True,
    history_limit: int = 60,
) -> dict[str, Any]:
    with db.connection() as conn:
        offer, calc = best_offer(conn, engine, product)
        watch_row = conn.execute(
            "SELECT * FROM watch_items WHERE product_id=?", (product["id"],)
        ).fetchone()
        history: list[dict[str, Any]] = []
        if include_history:
            rows = conn.execute(
                "SELECT * FROM price_snapshots WHERE product_id=? ORDER BY observed_at DESC LIMIT ?",
                (product["id"], history_limit),
            ).fetchall()
            history = [dict(row) for row in reversed(rows)]
        score = score_deal(conn, product, offer, calc) if offer and calc else None
        offers = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM offers WHERE product_id=? ORDER BY id", (product["id"],)
            ).fetchall()
        ]

    return {
        "product": product,
        "offer": offer,
        "calculation": calc,
        "offers": offers,
        "history": history,
        "score": score,
        "watch": dict(watch_row) if watch_row else None,
    }


def list_products(
    db: Database,
    engine: DutyEngine,
    *,
    query: str | None = None,
    category: str | None = None,
    warehouse: str | None = None,
    max_landed: float | None = None,
    min_score: float | None = None,
    watched_only: bool = False,
    limit: int = 100,
) -> list[dict[str, Any]]:
    with db.connection() as conn:
        rows = conn.execute("SELECT * FROM products ORDER BY updated_at DESC LIMIT 300").fetchall()
    result: list[dict[str, Any]] = []
    needle = (query or "").strip().lower()
    for row in rows:
        product = dict(row)
        if needle and needle not in product["title"].lower() and needle not in (product.get("ali_category") or "").lower():
            continue
        if category and product["category"] != category:
            continue
        payload = product_payload(db, engine, product, include_history=True, history_limit=30)
        offer = payload["offer"]
        calc = payload["calculation"]
        if offer is None or calc is None:
            continue
        if warehouse and offer["warehouse"] != warehouse:
            continue
        landed = float(calc["totals"]["landed_cost"])
        if max_landed is not None and landed > max_landed:
            continue
        if min_score is not None and float(payload["score"]["score"]) < min_score:
            continue
        if watched_only and payload["watch"] is None:
            continue
        payload["offer"]["landed_cost"] = landed
        result.append(payload)
    result.sort(
        key=lambda p: (
            -float(p["score"]["score"] if p["score"] else 0),
            float(p["calculation"]["totals"]["landed_cost"]),
        )
    )
    return result[: max(1, min(limit, 300))]


def run_deal_scan(
    db: Database,
    engine: DutyEngine,
    api_client: AliExpressClient | None,
    payload: dict[str, Any],
    secret_key: bytes | None = None,
    job_id: int | None = None,
) -> dict[str, Any]:
    rule: dict[str, Any] | None = None
    search_rule_id = payload.get("search_rule_id")
    with db.connection() as conn:
        if search_rule_id:
            row = conn.execute("SELECT * FROM search_rules WHERE id=?", (search_rule_id,)).fetchone()
            if row is None:
                raise ValueError(f"Suchregel {search_rule_id} nicht gefunden")
            rule = dict(row)
    keywords = str(payload.get("keywords") or (rule["keywords"] if rule else "") or "").strip()
    if not keywords:
        raise ValueError("Keine Suchbegriffe übergeben")
    if api_client is None:
        raise ApiNotConfigured("AliExpress-API nicht konfiguriert – Deal-Scan nicht möglich.")
    filters: dict[str, Any] = {}
    if rule:
        try:
            filters = json.loads(rule.get("filters_json") or "{}")
        except ValueError:
            filters = {}
    filters.update({k: v for k, v in payload.items() if k not in {"search_rule_id", "keywords"}})

    raw_products = api_client.search_products(
        keywords,
        page_size=int(filters.get("page_size") or 20),
        sort=filters.get("sort"),
        category_id=filters.get("category_id"),
        min_price=filters.get("min_price"),
        max_price=filters.get("max_price"),
    )

    scanned = 0
    stored = 0
    errors: list[str] = []
    qualified: list[dict[str, Any]] = []
    min_score = float(filters.get("min_score") or 0)
    max_landed = filters.get("max_landed")
    want_warehouse = filters.get("warehouse")
    want_category = filters.get("category")

    for item in raw_products:
        scanned += 1
        try:
            with db.connection() as conn:
                upsert_product_with_offer(conn, engine, item, source="api")
            stored += 1
        except Exception as exc:
            errors.append(f"{item.get('item_id', '?')}: {exc}")
            continue
        with db.connection() as conn:
            product_row = conn.execute(
                "SELECT * FROM products WHERE item_id=?", (item["item_id"],)
            ).fetchone()
        if product_row is None:
            continue
        product = dict(product_row)
        summary = product_payload(db, engine, product, include_history=True, history_limit=10)
        calc = summary["calculation"]
        if not calc:
            continue
        if want_warehouse and summary["offer"]["warehouse"] != want_warehouse:
            continue
        if want_category and product["category"] != want_category:
            continue
        landed = float(calc["totals"]["landed_cost"])
        if max_landed is not None and landed > float(max_landed):
            continue
        if summary["score"] and summary["score"]["score"] < min_score:
            continue
        qualified.append(summary)

    qualified.sort(key=lambda p: -float(p["score"]["score"] if p["score"] else 0))
    top = qualified[:10]
    notified = False
    if rule:
        with db.connection() as conn:
            conn.execute(
                "UPDATE search_rules SET last_run_at=?, updated_at=? WHERE id=?",
                (now_iso(), now_iso(), rule["id"]),
            )
    if secret_key and rule and rule.get("notify") and top:
        lines = []
        for entry in top[:5]:
            lines.append(
                f"• {entry['product']['title'][:90]} – {entry['calculation']['totals']['landed_cost']:.2f} € "
                f"(Score {entry['score']['score']})"
            )
        dispatch_alert(
            db,
            secret_key,
            f"AliDeals: {len(qualified)} Treffer für „{rule['name']}“",
            "\n".join(lines),
            alert_type="deal_scan",
            job_id=job_id,
        )
        notified = True

    return {
        "keywords": keywords,
        "scanned": scanned,
        "stored": stored,
        "qualified": len(qualified),
        "errors": errors[:10],
        "notified": notified,
        "top": [
            {
                "product_id": entry["product"]["id"],
                "item_id": entry["product"]["item_id"],
                "title": entry["product"]["title"],
                "landed_cost": entry["calculation"]["totals"]["landed_cost"],
                "score": entry["score"]["score"] if entry["score"] else 0,
                "url": entry["product"]["url"],
            }
            for entry in top
        ],
    }


def refresh_captured_offers(
    db: Database,
    engine: DutyEngine,
    api_client: AliExpressClient | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    if api_client is None:
        raise ApiNotConfigured("AliExpress-API nicht konfiguriert – Refresh nicht möglich.")
    limit = max(1, min(int(payload.get("limit") or 30), 100))
    with db.connection() as conn:
        rows = conn.execute(
            """SELECT DISTINCT p.* FROM products p
               JOIN offers o ON o.product_id = p.id
               WHERE o.source IN ('extension', 'manual') AND p.item_id GLOB '[0-9]*'
               ORDER BY p.updated_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    products = [dict(row) for row in rows]
    ids = [p["item_id"] for p in products if p["item_id"].isdigit()]
    if not ids:
        return {"refreshed": 0, "requested": 0, "errors": [], "note": "Keine Capture-Produkte mit Item-ID vorhanden."}
    fetched = api_client.product_details(ids)
    refreshed = 0
    errors: list[str] = []
    for item in fetched:
        try:
            with db.connection() as conn:
                upsert_product_with_offer(conn, engine, item, source="api")
            refreshed += 1
        except Exception as exc:
            errors.append(f"{item.get('item_id', '?')}: {exc}")
    return {"refreshed": refreshed, "requested": len(ids), "errors": errors[:10]}


def find_alternatives(
    db: Database,
    engine: DutyEngine,
    product_id: int,
    api_client: AliExpressClient | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        if row is None:
            raise KeyError(f"Produkt {product_id} nicht gefunden")
    reference_product = dict(row)
    reference = product_payload(db, engine, reference_product, include_history=False)
    if reference["offer"] is None or reference["calculation"] is None:
        raise ValueError("Referenzprodukt hat kein Angebot")
    reference_landed = float(reference["calculation"]["totals"]["landed_cost"])

    api_error: str | None = None
    tokens = [tok for tok in tokenize(reference_product["title"]) if len(tok) >= 3]
    query = " ".join(tokens[:6]) or reference_product["title"]
    api_used = False
    if api_client is not None and query:
        try:
            candidates = api_client.search_products(query, page_size=20)
            api_used = True
            for item in candidates:
                try:
                    with db.connection() as conn:
                        upsert_product_with_offer(conn, engine, item, source="api")
                except Exception:
                    continue
        except (ApiNotConfigured, ApiError) as exc:
            api_error = str(exc)

    with db.connection() as conn:
        candidate_rows = conn.execute(
            "SELECT * FROM products WHERE id != ? ORDER BY updated_at DESC LIMIT 250",
            (product_id,),
        ).fetchall()

    seen_items = {reference_product["item_id"]}
    alternatives: list[dict[str, Any]] = []
    for candidate_row in candidate_rows:
        candidate = dict(candidate_row)
        if candidate["item_id"] in seen_items:
            continue
        sim = similarity(reference_product, candidate)
        if sim["similarity"] < 0.28:
            continue
        summary = product_payload(db, engine, candidate, include_history=False)
        if summary["offer"] is None or summary["calculation"] is None:
            continue
        landed = float(summary["calculation"]["totals"]["landed_cost"])
        cheaper_by = round(reference_landed - landed, 2)
        if cheaper_by <= 0.004:
            continue
        seen_items.add(candidate["item_id"])
        alternatives.append(
            {
                "product": candidate,
                "offer": summary["offer"],
                "calculation": summary["calculation"],
                "landed_cost": landed,
                "cheaper_by": cheaper_by,
                "similarity": sim,
                "score": summary["score"],
            }
        )
    alternatives.sort(key=lambda entry: (-float(entry["similarity"]["similarity"]), entry["landed_cost"]))
    alternatives = alternatives[: max(1, min(limit, 30))]
    return {
        "reference": {
            "product": reference_product,
            "offer": reference["offer"],
            "landed_cost": reference_landed,
        },
        "query": query,
        "api_used": api_used,
        "api_error": api_error,
        "alternatives": alternatives,
    }

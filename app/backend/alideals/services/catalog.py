"""Produkte, Angebote und Preis-Snapshots speichern und Landed Cost berechnen."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..db import now_iso
from ..duty.engine import DutyEngine, is_eu_warehouse
from ..sources import urls


def _clean_str(value: Any, limit: int = 1000) -> str:
    return str(value or "").strip()[:limit]


def _num(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Ungültige Zahl: {value!r}") from None


def calculate_single_item(
    engine: DutyEngine,
    *,
    price: float,
    shipping: float,
    coins_discount: float,
    coupon_discount: float,
    category: str,
    warehouse: str,
    vat_included: bool,
    title: str = "",
    on_date: Any = None,
) -> dict[str, Any]:
    return engine.calculate(
        [
            {
                "id": "single",
                "title": title or "Artikel",
                "unit_price": price,
                "quantity": 1,
                "shipping": shipping,
                "coins_discount": coins_discount,
                "coupon_discount": coupon_discount,
                "category": category,
                "warehouse": warehouse,
                "vat_included": vat_included,
            }
        ],
        on_date=on_date,
    )


def upsert_product_with_offer(
    conn: sqlite3.Connection,
    engine: DutyEngine,
    data: dict[str, Any],
    source: str = "manual",
) -> dict[str, Any]:
    """Legt Produkt/Angebot/Snapshot an oder aktualisiert sie. data ist bereits validiert."""
    url = _clean_str(data.get("url"), 2000)
    if url:
        url = urls.normalize_url(url)
    item_id = _clean_str(data.get("item_id"), 64) or urls.extract_item_id(url)
    if not item_id:
        item_id = urls.canonical_key(url, None)
    title = _clean_str(data.get("title"), 500)
    if not title:
        raise ValueError("Titel fehlt")

    price = _num(data.get("price"))
    if price < 0:
        raise ValueError("Preis darf nicht negativ sein")
    shipping = max(0.0, _num(data.get("shipping")))
    coins = max(0.0, _num(data.get("coins_discount")))
    coupon = max(0.0, _num(data.get("coupon_discount")))
    original_price = data.get("original_price")
    original_price = _num(original_price) if original_price is not None else None
    vat_included = bool(data.get("vat_included", False))
    warehouse = "EU" if is_eu_warehouse(data.get("warehouse")) else "CN"
    currency = _clean_str(data.get("currency") or "EUR").upper()
    if currency != "EUR":
        raise ValueError("Nur EUR-Preise werden unterstützt (Währung im Shop auf EUR stellen).")

    ali_category = _clean_str(data.get("ali_category"), 300) or None
    explicit_category = _clean_str(data.get("category"), 40).lower() or None
    if explicit_category and explicit_category not in engine.categories:
        raise ValueError(f"Unbekannte Warenart: {explicit_category!r}")
    inferred = explicit_category or engine.guess_category(title, ali_category or "")
    seller = _clean_str(data.get("seller"), 200)
    now = now_iso()

    existing = conn.execute("SELECT * FROM products WHERE item_id=?", (item_id,)).fetchone()
    created = existing is None
    if existing is None:
        cur = conn.execute(
            """INSERT INTO products(item_id, title, url, image_url, category, ali_category,
                   warehouse, brand, gtin, specs, image_hash, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                item_id,
                title,
                url or None,
                _clean_str(data.get("image_url"), 2000) or None,
                inferred,
                ali_category,
                warehouse,
                _clean_str(data.get("brand"), 120) or None,
                _clean_str(data.get("gtin"), 80) or None,
                _clean_str(data.get("specs"), 2000) or None,
                _clean_str(data.get("image_hash"), 128) or None,
                now,
                now,
            ),
        )
        product_id = int(cur.lastrowid)
    else:
        product_id = int(existing["id"])
        category = explicit_category or (
            existing["category"] if existing["category"] and existing["category"] != "other" else inferred
        )
        conn.execute(
            """UPDATE products SET title=?, url=COALESCE(?, url), image_url=COALESCE(?, image_url),
                   category=?, ali_category=COALESCE(?, ali_category), warehouse=?,
                   brand=COALESCE(?, brand), gtin=COALESCE(?, gtin), specs=COALESCE(?, specs),
                   image_hash=COALESCE(?, image_hash), updated_at=?
               WHERE id=?""",
            (
                title,
                url or None,
                _clean_str(data.get("image_url"), 2000) or None,
                category,
                ali_category,
                warehouse,
                _clean_str(data.get("brand"), 120) or None,
                _clean_str(data.get("gtin"), 80) or None,
                _clean_str(data.get("specs"), 2000) or None,
                _clean_str(data.get("image_hash"), 128) or None,
                now,
                product_id,
            ),
        )

    product_row = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
    category = product_row["category"]

    offer_row = conn.execute(
        "SELECT * FROM offers WHERE product_id=? AND source=? AND seller=? AND warehouse=?",
        (product_id, source, seller, warehouse),
    ).fetchone()
    raw_json = json.dumps(data.get("raw") or {}, ensure_ascii=False)[:20000]
    bundle_json = (
        json.dumps(data["bundle"], ensure_ascii=False)
        if isinstance(data.get("bundle"), (dict, list))
        else _clean_str(data.get("bundle"), 2000) or None
    )
    if offer_row is None:
        cur = conn.execute(
            """INSERT INTO offers(product_id, source, seller, price, original_price, shipping,
                   coins_discount, coupon_discount, coupon_code, vat_included, currency,
                   warehouse, rating, orders, stock, delivery_days, bundle_json, url,
                   observed_at, raw_json)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                product_id,
                source,
                seller,
                price,
                original_price,
                shipping,
                coins,
                coupon,
                _clean_str(data.get("coupon_code"), 100) or None,
                1 if vat_included else 0,
                "EUR",
                warehouse,
                data.get("rating"),
                data.get("orders"),
                data.get("stock"),
                _clean_str(data.get("delivery_days"), 120) or None,
                bundle_json,
                url or None,
                now,
                raw_json,
            ),
        )
        offer_id = int(cur.lastrowid)
    else:
        offer_id = int(offer_row["id"])
        conn.execute(
            """UPDATE offers SET price=?, original_price=?, shipping=?, coins_discount=?,
                   coupon_discount=?, coupon_code=?, vat_included=?, warehouse=?, rating=?,
                   orders=?, stock=?, delivery_days=?, bundle_json=?, url=?, observed_at=?,
                   raw_json=? WHERE id=?""",
            (
                price,
                original_price,
                shipping,
                coins,
                coupon,
                _clean_str(data.get("coupon_code"), 100) or None,
                1 if vat_included else 0,
                warehouse,
                data.get("rating"),
                data.get("orders"),
                data.get("stock"),
                _clean_str(data.get("delivery_days"), 120) or None,
                bundle_json,
                url or None,
                now,
                raw_json,
                offer_id,
            ),
        )

    calculation = calculate_single_item(
        engine,
        price=price,
        shipping=shipping,
        coins_discount=coins,
        coupon_discount=coupon,
        category=category,
        warehouse=warehouse,
        vat_included=vat_included,
        title=title,
    )
    landed = calculation["totals"]["landed_cost"]

    conn.execute(
        """INSERT INTO price_snapshots(product_id, offer_id, price, shipping, coins_discount,
               coupon_discount, vat_included, warehouse, landed_cost, observed_at, source)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            product_id,
            offer_id,
            price,
            shipping,
            coins,
            coupon,
            1 if vat_included else 0,
            warehouse,
            landed,
            now,
            source,
        ),
    )

    offer_row = conn.execute("SELECT * FROM offers WHERE id=?", (offer_id,)).fetchone()
    return {
        "product": dict(product_row),
        "offer": dict(offer_row),
        "calculation": calculation,
        "created": created,
    }

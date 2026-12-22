from __future__ import annotations

import pytest

from alideals.services.deals import (
    find_alternatives,
    product_payload,
    refresh_captured_offers,
    run_deal_scan,
)
from alideals.services.watches import add_watch, check_watchlist
from alideals.sources.aliexpress_api import ApiNotConfigured
from alideals.sources.capture import store_capture


def capture(db, engine, *, item_id="1005001111111111", title="USB C Kabel 2m 100W Nylon", price=12.0, **overrides):
    payload = {
        "url": f"https://www.aliexpress.com/item/{item_id}.html",
        "title": title,
        "price": price,
        "shipping": 0.0,
        "vat_included": True,
        "category": "accessories",
        "warehouse": "CN",
    }
    payload.update(overrides)
    return store_capture(db, engine, payload, source="manual")


def api_item(item_id, title, price, **overrides):
    data = {
        "item_id": item_id,
        "url": f"https://www.aliexpress.com/item/{item_id}.html",
        "title": title,
        "price": price,
        "original_price": None,
        "shipping": 0.0,
        "coins_discount": 0.0,
        "coupon_discount": 0.0,
        "currency": "EUR",
        "warehouse": "CN",
        "vat_included": True,
        "seller": "Shop",
        "rating": 4.8,
        "orders": 800,
        "image_url": None,
        "ali_category": "Computer > Cables",
        "category": None,
        "raw": {},
        "affiliate_link": None,
    }
    data.update(overrides)
    return data


class FakeApi:
    def __init__(self, search=None, details=None):
        self.search_results = search or []
        self.detail_results = details or []
        self.search_calls = []
        self.detail_calls = []

    def search_products(self, keywords="", **kwargs):
        self.search_calls.append((keywords, kwargs))
        return list(self.search_results)

    def product_details(self, item_ids):
        self.detail_calls.append(list(item_ids))
        return [item for item in self.detail_results if item["item_id"] in item_ids]


def get_product(db, item_id):
    row = db.fetch_one("SELECT * FROM products WHERE item_id=?", (item_id,))
    assert row is not None
    return row


def test_deal_score_uses_history(db, engine):
    first = capture(db, engine, price=20.0)
    product_id = first["product"]["id"]
    with db.connection() as conn:
        conn.execute(
            "UPDATE offers SET observed_at='2026-01-01T00:00:00Z' WHERE product_id=?", (product_id,)
        )
        conn.execute(
            "UPDATE price_snapshots SET observed_at='2026-01-01T00:00:00Z' WHERE product_id=?",
            (product_id,),
        )
    capture(db, engine, price=15.0)
    with db.connection() as conn:
        conn.execute(
            "UPDATE offers SET observed_at='2026-02-01T00:00:00Z' WHERE product_id=?", (product_id,)
        )
        conn.execute(
            "UPDATE price_snapshots SET observed_at='2026-02-01T00:00:00Z' WHERE product_id=? AND offer_id IN "
            "(SELECT id FROM offers WHERE product_id=?)",
            (product_id, product_id),
        )
    # Aktueller Preis 10 € (Landed 15 €), Historie 25 € und 20 €.
    capture(db, engine, price=10.0)
    product = get_product(db, "1005001111111111")
    payload = product_payload(db, engine, product)
    score = payload["score"]
    assert payload["calculation"]["totals"]["landed_cost"] == 15.0
    assert score["is_all_time_low"] is True
    assert score["confidence"] == "mittel"
    assert score["price_drop_pct"] >= 30
    assert score["score"] >= 55
    assert any("Median" in reason for reason in score["reasons"])


def test_score_without_history_has_low_confidence(db, engine):
    result = capture(db, engine, price=12.0)
    payload = product_payload(db, engine, result["product"])
    assert payload["score"]["confidence"] == "niedrig"
    assert payload["score"]["is_all_time_low"] is False


def test_run_deal_scan_with_fake_api_and_alert(db, engine):
    fake = FakeApi(
        search=[
            api_item("1005002222222221", "USB C Kabel 2m 100W", 8.0),
            api_item("1005002222222222", "USB C Kabel 1m 60W", 5.0),
        ]
    )
    with db.connection() as conn:
        cur = conn.execute(
            "INSERT INTO search_rules(name, keywords, filters_json, cron, enabled, notify, created_at, updated_at) "
            "VALUES('Kabel', 'usb c kabel', '{}', '0 */6 * * *', 1, 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        rule_id = cur.lastrowid
    stats = run_deal_scan(
        db, engine, fake, {"search_rule_id": rule_id}, secret_key=b"s" * 32
    )
    assert stats["scanned"] == 2
    assert stats["stored"] == 2
    assert stats["qualified"] == 2
    assert stats["notified"] is True
    assert len(stats["top"]) == 2
    with db.connection() as conn:
        alerts = conn.execute("SELECT * FROM alerts WHERE alert_type='deal_scan'").fetchall()
        rule = conn.execute("SELECT * FROM search_rules WHERE id=?", (rule_id,)).fetchone()
    assert len(alerts) == 1
    assert "Kabel" in alerts[0]["title"]
    assert rule["last_run_at"] is not None
    assert fake.search_calls[0][0] == "usb c kabel"

    # Filter greifen
    with db.connection() as conn:
        conn.execute(
            "UPDATE search_rules SET filters_json=? WHERE id=?",
            ('{"min_score": 99, "max_landed": 5}', rule_id),
        )
    fake2 = FakeApi(search=[api_item("1005003333333331", "Teuer", 50.0)])
    filtered = run_deal_scan(db, engine, fake2, {"search_rule_id": rule_id}, secret_key=None)
    assert filtered["scanned"] == 1 and filtered["qualified"] == 0
    assert filtered["notified"] is False


def test_deal_scan_without_api_raises(db, engine):
    with pytest.raises(ApiNotConfigured):
        run_deal_scan(db, engine, None, {"keywords": "usb"})


def test_refresh_captured_offers(db, engine):
    captured = capture(db, engine, price=20.0)
    fake = FakeApi(details=[api_item("1005001111111111", "USB C Kabel 2m 100W Nylon", 12.0)])
    stats = refresh_captured_offers(db, engine, fake, {"limit": 10})
    assert stats["refreshed"] == 1
    assert stats["requested"] == 1
    product = get_product(db, "1005001111111111")
    payload = product_payload(db, engine, product)
    assert payload["offer"]["price"] == 12.0
    assert payload["offer"]["source"] == "api"
    assert payload["calculation"]["totals"]["landed_cost"] == 17.0
    assert len(payload["history"]) == 2
    assert captured["product"]["id"] == product["id"]


def test_find_alternatives_with_api(db, engine):
    reference = capture(db, engine, item_id="1005001111111111", price=12.0)
    fake = FakeApi(
        search=[
            api_item("1005004444444441", "USB C Kabel 2m 100W Nylon geflochten", 8.0),
            api_item("1005004444444442", "Holzschneidebrett Küche Bambus", 8.0, vat_included=True),
        ]
    )
    result = find_alternatives(db, engine, reference["product"]["id"], api_client=fake)
    assert result["api_used"] is True
    assert result["reference"]["landed_cost"] == 17.0
    assert len(result["alternatives"]) == 1
    alt = result["alternatives"][0]
    assert alt["product"]["item_id"] == "1005004444444441"
    assert alt["landed_cost"] == 13.0
    assert alt["cheaper_by"] == 4.0
    assert "usb" in result["query"]


def test_find_alternatives_local_fallback(db, engine):
    reference = capture(db, engine, item_id="1005001111111111", price=12.0)
    capture(db, engine, item_id="1005005555555551", title="USB C Kabel 2m 100W Nylon geflochten", price=8.0)
    result = find_alternatives(db, engine, reference["product"]["id"], api_client=None)
    assert result["api_used"] is False
    assert len(result["alternatives"]) == 1


def test_watchlist_check_alerts_once(db, engine):
    captured = capture(db, engine, price=20.0)
    product_id = captured["product"]["id"]
    with db.connection() as conn:
        add_watch(conn, product_id, target_landed_cost=20.0, notify_drop_pct=5.0, all_time_low=True)
    fake = FakeApi(details=[api_item("1005001111111111", "USB C Kabel 2m 100W Nylon", 10.0)])
    stats = check_watchlist(db, engine, fake, {}, secret_key=b"s" * 32)
    assert stats["checked"] == 1
    assert stats["refreshed"] == 1
    assert stats["alerts"] == 1
    with db.connection() as conn:
        watch = conn.execute("SELECT * FROM watch_items WHERE product_id=?", (product_id,)).fetchone()
        alerts = conn.execute("SELECT * FROM alerts").fetchall()
    assert float(watch["last_alert_landed"]) == 15.0
    assert watch["last_alert_at"] is not None
    assert len(alerts) == 1
    assert "Zielpreis erreicht" in alerts[0]["body"]

    second = check_watchlist(db, engine, fake, {}, secret_key=b"s" * 32)
    assert second["alerts"] == 0
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM alerts").fetchone()["c"] == 1


def test_watchlist_without_api_checks_local_only(db, engine):
    captured = capture(db, engine, price=20.0)
    with db.connection() as conn:
        add_watch(conn, captured["product"]["id"], target_landed_cost=30.0)
    stats = check_watchlist(db, engine, None, {}, secret_key=None)
    assert stats["checked"] == 1
    assert stats["api_skipped"] is True
    # Lokaler Zielpreis wird erreicht (Landed 25 <= 30) und als UI-Alert gespeichert.
    assert stats["alerts"] == 1

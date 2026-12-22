from __future__ import annotations

import time
from urllib.parse import urlparse

import pytest

from conftest import login

URL_A = "https://www.aliexpress.com/item/1005001234567890.html"
URL_B = "https://de.aliexpress.com/item/1005009876543210.html"


def capture_payload(**overrides):
    data = {
        "url": URL_A,
        "title": "USB C Kabel 2m 100W Nylon",
        "price": 12.0,
        "shipping": 2.0,
        "vat_included": True,
        "category": "accessories",
        "warehouse": "CN",
    }
    data.update(overrides)
    return data


def add_product(auth_client, **overrides):
    response = auth_client.post("/api/products", json=capture_payload(**overrides))
    assert response.status_code == 200, response.text
    return response.json()


def test_health_and_auth_flow(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/products").status_code == 401
    bad = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401
    assert client.get("/api/auth/me").json() == {"authenticated": False}
    csrf = login(client)
    me = client.get("/api/auth/me").json()
    assert me["authenticated"] is True
    # Mutierender Aufruf ohne CSRF-Header muss scheitern
    client.headers.pop("X-CSRF-Token", None)
    blocked = client.post("/api/products", json=capture_payload())
    assert blocked.status_code == 403
    client.headers["X-CSRF-Token"] = csrf
    ok = client.post("/api/products", json=capture_payload())
    assert ok.status_code == 200


def test_manual_capture_and_alternatives(auth_client):
    first = add_product(auth_client)
    assert first["created"] is True
    assert first["summary"]["calculation"]["totals"]["landed_cost"] == 19.0
    assert first["summary"]["product"]["category"] == "accessories"
    second = add_product(
        auth_client,
        url=URL_B,
        title="USB C Kabel 2m 100W Nylon geflochten",
        price=8.0,
        shipping=0.0,
    )
    assert second["summary"]["calculation"]["totals"]["landed_cost"] == 13.0

    products = auth_client.get("/api/products").json()
    assert products["count"] == 2
    filtered = auth_client.get("/api/products", params={"max_landed": 15}).json()
    assert filtered["count"] == 1
    assert filtered["items"][0]["product"]["item_id"] == "1005009876543210"

    product_id = first["product"]["id"]
    detail = auth_client.get(f"/api/products/{product_id}").json()
    assert len(detail["history"]) == 1
    assert detail["offer"]["price"] == 12.0

    alternatives = auth_client.get(f"/api/products/{product_id}/alternatives").json()
    assert alternatives["api_used"] is False
    assert len(alternatives["alternatives"]) == 1
    alt = alternatives["alternatives"][0]
    assert alt["product"]["item_id"] == "1005009876543210"
    assert alt["cheaper_by"] == 6.0
    assert alt["similarity"]["similarity"] >= 0.5

    history = auth_client.get(f"/api/products/{product_id}/history").json()
    assert len(history["items"]) == 1
    assert auth_client.delete(f"/api/products/{product_id}").status_code == 200
    assert auth_client.get(f"/api/products/{product_id}").status_code == 404


def test_capture_validation(auth_client):
    bad_url = auth_client.post("/api/products", json=capture_payload(url="https://evil.example/item/1234567890.html"))
    assert bad_url.status_code == 400
    short = auth_client.post(
        "/api/products",
        json=capture_payload(url="https://a.aliexpress.com/_m0abc", title="Test"),
    )
    assert short.status_code == 400
    assert "Kurzlink" in short.json()["detail"]
    usd = auth_client.post("/api/products", json=capture_payload(currency="USD"))
    assert usd.status_code == 422
    neg = auth_client.post("/api/products", json=capture_payload(price=-1))
    assert neg.status_code == 422


def test_watchlist_crud(auth_client):
    product = add_product(auth_client)
    product_id = product["product"]["id"]
    added = auth_client.post(
        "/api/watchlist",
        json={"product_id": product_id, "target_landed_cost": 100.0, "notify_drop_pct": 5.0},
    )
    assert added.status_code == 200, added.text
    assert added.json()["watch"]["target_landed_cost"] == 100.0
    listing = auth_client.get("/api/watchlist").json()
    assert listing["count"] == 1
    patched = auth_client.patch(
        f"/api/watchlist/{product_id}", json={"target_landed_cost": 15.0, "enabled": False}
    )
    assert patched.status_code == 200
    assert patched.json()["watch"]["target_landed_cost"] == 15.0
    assert patched.json()["watch"]["enabled"] == 0
    assert auth_client.delete(f"/api/watchlist/{product_id}").status_code == 200
    assert auth_client.get("/api/watchlist").json()["count"] == 0
    missing = auth_client.post("/api/watchlist", json={"product_id": 99999})
    assert missing.status_code == 404


def test_basket_optimizer_flow(auth_client):
    created = auth_client.post("/api/baskets", json={"name": "Testkorb"})
    assert created.status_code == 200
    basket_id = created.json()["basket"]["id"]

    first = auth_client.post(
        f"/api/baskets/{basket_id}/items",
        json={
            "title": "Kabel A",
            "unit_price": 20.0,
            "category": "accessories",
            "vat_included": True,
        },
    )
    assert first.status_code == 200, first.text
    second = auth_client.post(
        f"/api/baskets/{basket_id}/items",
        json={
            "title": "Kabel B",
            "unit_price": 30.0,
            "category": "accessories",
            "vat_included": True,
        },
    )
    detail = second.json()
    assert detail["calculation"]["totals"]["duty"] == 3.0
    assert detail["calculation"]["totals"]["handling"] == 2.0
    assert detail["calculation"]["totals"]["landed_cost"] == 55.0
    opportunities = detail["calculation"]["optimizer"]["bundle_opportunities"]
    assert opportunities[0]["units"] == 2
    assert opportunities[0]["bundle_saving_if_combining_units"] == 5.0

    third = auth_client.post(
        f"/api/baskets/{basket_id}/items",
        json={
            "title": "T-Shirt",
            "unit_price": 20.0,
            "category": "clothing",
            "vat_included": True,
        },
    )
    calc = third.json()["calculation"]
    assert calc["totals"]["duty"] == 6.0
    assert calc["totals"]["handling"] == 4.0
    assert calc["totals"]["landed_cost"] == 80.0

    item_id = third.json()["added_item_id"]
    patched = auth_client.patch(
        f"/api/baskets/{basket_id}/items/{item_id}", json={"quantity": 2, "warehouse": "EU"}
    )
    assert patched.status_code == 200
    assert patched.json()["calculation"]["totals"]["landed_cost"] == 95.0
    bad_cat = auth_client.patch(
        f"/api/baskets/{basket_id}/items/{item_id}", json={"category": "quatsch"}
    )
    assert bad_cat.status_code == 400
    deleted = auth_client.delete(f"/api/baskets/{basket_id}/items/{item_id}")
    assert deleted.status_code == 200
    assert deleted.json()["calculation"]["totals"]["landed_cost"] == 55.0

    # Position aus Produkt befüllen
    product = add_product(auth_client)
    from_product = auth_client.post(
        f"/api/baskets/{basket_id}/items", json={"product_id": product["product"]["id"]}
    )
    assert from_product.status_code == 200
    assert from_product.json()["items"][-1]["unit_price"] == 12.0

    optimize = auth_client.get(f"/api/baskets/{basket_id}/optimize")
    assert optimize.status_code == 200
    assert "optimizer" in optimize.json()
    baskets = auth_client.get("/api/baskets").json()["items"]
    assert baskets[0]["item_count"] == 3
    assert auth_client.delete(f"/api/baskets/{basket_id}").status_code == 200


def test_stateless_duty_endpoints_and_categories(auth_client):
    payload = {
        "items": [
            {
                "title": "Kabel",
                "unit_price": 20.0,
                "category": "accessories",
                "vat_included": True,
                "warehouse": "CN",
            }
        ],
        "date": "2026-11-15",
    }
    calc = auth_client.post("/api/duty/calculate", json=payload)
    assert calc.status_code == 200, calc.text
    assert calc.json()["totals"]["duty"] == 3.0
    assert calc.json()["fee_per_category"] == 5.0
    opt = auth_client.post("/api/duty/optimize", json=payload)
    assert opt.status_code == 200
    assert opt.json()["optimizer"]["bundle_opportunities"][0]["fee_per_category"] == 5.0

    cats = auth_client.get("/api/duty/categories").json()
    assert cats["profile"]["country"] == "DE"
    assert any(c["code"] == "accessories" for c in cats["categories"])
    assert len(cats["rules"]) == 3
    patched = auth_client.patch(
        "/api/duty/categories/accessories", json={"duty_rate": 9.5, "vat_rate": 19.0}
    )
    assert patched.status_code == 200
    assert patched.json()["duty_rate"] == 9.5
    high = auth_client.post(
        "/api/duty/calculate",
        json={
            "items": [
                {
                    "title": "Teuer",
                    "unit_price": 200.0,
                    "category": "accessories",
                    "vat_included": False,
                    "warehouse": "CN",
                }
            ],
            "date": "2026-11-15",
        },
    ).json()
    assert high["totals"]["duty"] == 19.0
    rule_id = cats["rules"][-1]["id"]
    rule_patch = auth_client.patch(
        f"/api/duty/rules/{rule_id}", json={"low_handling_per_category": 2.5}
    )
    assert rule_patch.status_code == 200
    recalc = auth_client.post("/api/duty/calculate", json=payload).json()
    assert recalc["totals"]["handling"] == 2.5


def test_jobs_and_search_rules(auth_client):
    jobs = auth_client.get("/api/jobs").json()["items"]
    assert len(jobs) == 3
    assert any(job["job_type"] == "maintenance" for job in jobs)

    bad = auth_client.post(
        "/api/jobs",
        json={"name": "Kaputt", "job_type": "maintenance", "cron": "kein cron", "enabled": True},
    )
    assert bad.status_code == 400
    created = auth_client.post(
        "/api/jobs",
        json={
            "name": "Test-Wartung",
            "job_type": "maintenance",
            "cron": "*/5 * * * *",
            "enabled": True,
        },
    )
    assert created.status_code == 200, created.text
    job = created.json()
    assert job["next_run_at"]
    assert len(job["next_runs"]) == 3
    job_id = job["id"]
    patched = auth_client.patch(f"/api/jobs/{job_id}", json={"enabled": False})
    assert patched.json()["enabled"] is False
    assert patched.json()["next_run_at"] is None

    started = auth_client.post(f"/api/jobs/{job_id}/run")
    assert started.status_code == 200
    runs = []
    for _ in range(40):
        runs = auth_client.get(f"/api/jobs/{job_id}/runs").json()["items"]
        if runs and runs[0]["status"] != "running":
            break
        time.sleep(0.05)
    assert runs and runs[0]["status"] == "ok", runs
    assert runs[0]["trigger"] == "manual"
    detail = auth_client.get(f"/api/jobs/{job_id}").json()
    assert detail["job"]["enabled"] is False
    assert detail["job"]["last_status"] == "ok"
    assert auth_client.delete(f"/api/jobs/{job_id}").status_code == 200

    scan = auth_client.post(
        "/api/jobs",
        json={
            "name": "Scan ohne API",
            "job_type": "deal_scan",
            "cron": "0 */6 * * *",
            "payload": {"keywords": "usb kabel"},
            "enabled": False,
        },
    ).json()
    auth_client.post(f"/api/jobs/{scan['id']}/run")
    scan_runs = []
    for _ in range(40):
        scan_runs = auth_client.get(f"/api/jobs/{scan['id']}/runs").json()["items"]
        if scan_runs and scan_runs[0]["status"] != "running":
            break
        time.sleep(0.05)
    assert scan_runs[0]["status"] == "error"
    assert "nicht konfiguriert" in (scan_runs[0]["error"] or "")

    rule = auth_client.post(
        "/api/search-rules",
        json={
            "name": "USB-C Regal",
            "keywords": "usb c kabel",
            "category": "accessories",
            "cron": "0 */12 * * *",
            "enabled": False,
            "notify": True,
        },
    )
    assert rule.status_code == 200, rule.text
    rule_data = rule.json()
    assert rule_data["job_id"]
    assert rule_data["job"]["job_type"] == "deal_scan"
    assert rule_data["job"]["enabled"] is False
    updated = auth_client.patch(
        f"/api/search-rules/{rule_data['id']}", json={"enabled": True, "cron": "0 */4 * * *"}
    )
    assert updated.status_code == 200
    assert updated.json()["job"]["enabled"] is True
    assert updated.json()["job"]["cron"] == "0 */4 * * *"
    assert auth_client.delete(f"/api/search-rules/{rule_data['id']}").status_code == 200
    remaining = auth_client.get("/api/jobs").json()["items"]
    assert all(job["payload"].get("search_rule_id") != rule_data["id"] for job in remaining)


def test_capture_token_flow(auth_client):
    token_resp = auth_client.post("/api/settings/capture-tokens", json={"name": "Test-Popup"})
    assert token_resp.status_code == 200, token_resp.text
    raw = token_resp.json()["token"]
    token_id = token_resp.json()["id"]
    assert raw.startswith("adc_")

    headers = {"X-Capture-Token": raw}
    status_resp = auth_client.get("/api/v1/capture/status", headers=headers)
    assert status_resp.status_code == 200
    assert status_resp.json()["token_name"] == "Test-Popup"

    captured = auth_client.post(
        "/api/v1/capture",
        headers=headers,
        json=capture_payload(url=URL_B, title="USB-C Kabel 1m", price=9.0, shipping=0.0),
    )
    assert captured.status_code == 200, captured.text
    body = captured.json()
    assert body["summary"]["calculation"]["totals"]["landed_cost"] == 14.0
    assert body["captured_by"] == "Test-Popup"
    assert auth_client.post(
        "/api/v1/capture", headers={"X-Capture-Token": "adc_falsch"}, json=capture_payload()
    ).status_code == 401

    revoked = auth_client.delete(f"/api/settings/capture-tokens/{token_id}")
    assert revoked.status_code == 200
    assert auth_client.get("/api/v1/capture/status", headers=headers).status_code == 401


def test_settings_api_and_channels(auth_client):
    overview = auth_client.get("/api/settings").json()
    assert overview["api"]["configured"] is False
    saved = auth_client.put(
        "/api/settings/api",
        json={
            "app_key": "demo_key_12345",
            "app_secret": "super_secret_value",
            "tracking_id": "track1",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["api"]["configured"] is True
    assert "super_secret_value" not in saved.text
    overview = auth_client.get("/api/settings").json()
    assert overview["api"]["configured"] is True
    assert "app_secret" not in overview["api"]

    test_resp = auth_client.post("/api/settings/api/test")
    assert test_resp.status_code == 200
    assert test_resp.json()["ok"] is False

    bad_channel = auth_client.post(
        "/api/settings/channels",
        json={"name": "TG", "channel_type": "telegram", "config": {"bot_token": "x"}},
    )
    assert bad_channel.status_code == 400
    channel = auth_client.post(
        "/api/settings/channels",
        json={"name": "Ntfy", "channel_type": "ntfy", "config": {"topic": "geheim-topic"}},
    )
    assert channel.status_code == 200, channel.text
    channel_data = channel.json()
    assert "geheim-topic" not in str(channel_data["config_masked"])
    channel_id = channel_data["id"]
    toggled = auth_client.patch(f"/api/settings/channels/{channel_id}", json={"enabled": False})
    assert toggled.json()["enabled"] is False
    assert auth_client.delete(f"/api/settings/channels/{channel_id}").status_code == 200

    cleared = auth_client.put("/api/settings/api", json={"clear": True})
    assert cleared.status_code == 200
    assert cleared.json()["api"]["configured"] is False

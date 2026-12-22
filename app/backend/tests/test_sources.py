from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest

from alideals.auth import (
    create_capture_token,
    hash_capture_token,
    hash_password,
    load_or_create_secret,
    make_session_token,
    verify_capture_token,
    verify_password,
    verify_session_token,
)
from alideals.notify import (
    decrypt_config,
    dispatch_alert,
    encrypt_config,
    mask_config,
    send_channel,
    validate_channel,
)
from alideals.services.matching import similarity, tokenize
from alideals.sources import urls
from alideals.sources.aliexpress_api import (
    AliExpressClient,
    ApiError,
    ApiNotConfigured,
    normalize_product,
    sign_request,
)


def test_url_extraction_variants():
    assert urls.is_aliexpress_url("https://www.aliexpress.com/item/1005001234567890.html")
    assert urls.is_aliexpress_url("http://de.aliexpress.com/item/1005001234567890.html?spm=abc")
    assert urls.is_aliexpress_url("https://www.aliexpress.us/item/3256801234567890.html")
    assert not urls.is_aliexpress_url("https://aliexpress.com.evil.example/item/1234567890.html")
    assert not urls.is_aliexpress_url("https://example.com/item/1234567890.html")
    assert urls.extract_item_id("https://www.aliexpress.com/item/1005001234567890.html") == "1005001234567890"
    assert urls.extract_item_id("https://de.aliexpress.com/item/1005001234567890.html?spm=x") == "1005001234567890"
    assert urls.extract_item_id("https://www.aliexpress.us/item/3256801234567890.html") == "3256801234567890"
    assert urls.extract_item_id("https://www.aliexpress.com/i/1005001234567890.html") == "1005001234567890"
    assert urls.extract_item_id("https://www.aliexpress.com/x?productId=1005009999999999") == "1005009999999999"
    assert urls.extract_item_id("https://a.aliexpress.com/_m0abc") is None
    assert urls.is_short_link("https://a.aliexpress.com/_m0abc")
    assert urls.canonical_key("https://www.aliexpress.com/item/1005001234567890.html") == "1005001234567890"
    assert urls.canonical_key("https://a.aliexpress.com/_m0abc").startswith("url:")


def test_password_and_session_tokens(tmp_path):
    stored = hash_password("geheim123")
    assert verify_password("geheim123", stored)
    assert not verify_password("falsch", stored)
    secret = load_or_create_secret(tmp_path / "secret.key")
    again = load_or_create_secret(tmp_path / "secret.key")
    assert secret == again and len(secret) == 32
    token = make_session_token("admin", secret, ttl=60)
    assert verify_session_token(token, secret, ttl=60) == "admin"
    assert verify_session_token(token + "x", secret, ttl=60) is None
    assert verify_session_token(token, b"other" * 8, ttl=60) is None


def test_capture_token_hash_and_verify(db):
    with db.connection() as conn:
        token_id, raw = create_capture_token(conn, "Popup")
    assert raw.startswith("adc_")
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM capture_tokens WHERE id=?", (token_id,)).fetchone()
        assert row["token_hash"] == hash_capture_token(raw)
        assert verify_capture_token(conn, raw)["name"] == "Popup"
        assert verify_capture_token(conn, raw + "x") is None
        assert verify_capture_token(conn, "falsch") is None


def test_matching_similarity():
    ref = {"title": "USB C Kabel 2m 100W Nylon", "category": "accessories"}
    same = {"title": "USB C Kabel 2m 100W Nylon geflochten", "category": "accessories"}
    other = {"title": "Holzschneidebrett Küche Bambus", "category": "home"}
    assert similarity(ref, same)["similarity"] > 0.6
    assert similarity(ref, same)["confidence"] == "hoch"
    assert similarity(ref, other)["similarity"] < 0.2
    gtin_a = {"title": "X", "gtin": "1234567890123"}
    gtin_b = {"title": "Y", "gtin": "1234567890123"}
    assert similarity(gtin_a, gtin_b)["similarity"] >= 0.5
    assert "usb" in tokenize("USB-C Kabel 2m – NEU 2024")


def test_sign_request_modes():
    params = {"method": "aliexpress.affiliate.product.query", "app_key": "k", "keywords": "usb"}
    sig = sign_request(params, "secret", "hmac_sha256")
    assert len(sig) == 64 and sig == sig.upper()
    assert sign_request(params, "secret", "hmac_sha256") == sig
    assert sign_request({**params, "keywords": "other"}, "secret", "hmac_sha256") != sig
    assert sign_request(params, "secret", "hmac_sha256_method") != sig
    md5 = sign_request(params, "secret", "md5")
    assert len(md5) == 32 and md5 == md5.upper()
    assert "sign" not in params


def test_normalize_product_api_fields():
    raw = {
        "product_id": "1005001234567890",
        "product_title": "USB C Kabel 2m",
        "target_sale_price": "12.99",
        "target_original_price": "19.99",
        "product_detail_url": "https://www.aliexpress.com/item/1005001234567890.html",
        "product_main_image_url": "https://img.example/x.jpg",
        "shop_name": "Shop X",
        "evaluate_rate": "96.5%",
        "lastest_volume": "1234",
        "first_level_category_name": "Computer",
        "second_level_category_name": "Cables",
        "ship_from_country": "ES",
        "promotion_link": "https://s.click.aliexpress.com/e/_abc",
        "shipping_fee": "1.50",
    }
    product = normalize_product(raw)
    assert product["item_id"] == "1005001234567890"
    assert product["title"] == "USB C Kabel 2m"
    assert product["price"] == 12.99
    assert product["original_price"] == 19.99
    assert product["shipping"] == 1.5
    assert product["rating"] == 4.83
    assert product["orders"] == 1234
    assert product["warehouse"] == "EU"
    assert product["ali_category"] == "Computer > Cables"
    assert product["url"] == "https://www.aliexpress.com/item/1005001234567890.html"
    assert product["affiliate_link"].startswith("https://s.click.")
    assert product["currency"] == "EUR"
    with pytest.raises(ApiError):
        normalize_product({"product_title": "Ohne ID"})


def test_api_client_search_and_signing():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = parse_qs(request.content.decode())
        captured["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "aliexpress_affiliate_product_query_response": {
                    "resp_result": {
                        "resp_code": 200,
                        "resp_msg": "ok",
                        "result": {
                            "products": {
                                "product": [
                                    {
                                        "product_id": "1005001111111111",
                                        "product_title": "Testprodukt",
                                        "target_sale_price": "5.00",
                                        "target_original_price": "9.00",
                                        "product_detail_url": "https://www.aliexpress.com/item/1005001111111111.html",
                                        "evaluate_rate": "95%",
                                        "lastest_volume": "42",
                                    }
                                ]
                            }
                        },
                    }
                }
            },
        )

    transport = httpx.MockTransport(handler)
    client = AliExpressClient(
        {
            "app_key": "appkey",
            "app_secret": "appsecret",
            "access_token": "token123",
            "tracking_id": "track1",
            "api_base": "https://api.example/sync",
        },
        transport=transport,
        retries=0,
    )
    products = client.search_products("usb kabel", page_size=5)
    assert len(products) == 1 and products[0]["price"] == 5.0
    body = captured["body"]
    assert captured["url"] == "https://api.example/sync"
    assert body["method"] == ["aliexpress.affiliate.product.query"]
    assert body["app_key"] == ["appkey"]
    assert body["keywords"] == ["usb kabel"]
    assert body["target_currency"] == ["EUR"]
    assert body["access_token"] == ["token123"]
    assert body["sign"][0]
    assert body["page_size"] == ["5"]

    def error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "aliexpress_affiliate_product_query_response": {
                    "resp_result": {"resp_code": 400, "resp_msg": "bad request", "result": None}
                }
            },
        )

    bad_client = AliExpressClient(
        {"app_key": "k", "app_secret": "s", "api_base": "https://api.example/sync"},
        transport=httpx.MockTransport(error_handler),
        retries=0,
    )
    with pytest.raises(ApiError, match="bad request"):
        bad_client.search_products("x")
    with pytest.raises(ApiNotConfigured):
        AliExpressClient({})


def test_notify_encryption_validation_and_mask():
    secret = b"x" * 32
    config = {"topic": "geheim-topic", "server": "https://ntfy.sh"}
    token = encrypt_config(config, secret)
    assert "geheim" not in token
    assert decrypt_config(token, secret) == config
    with pytest.raises(ValueError):
        decrypt_config(token, b"y" * 32)
    assert "geheim" not in json.dumps(mask_config("ntfy", config))
    validate_channel("ntfy", config)
    validate_channel("telegram", {"bot_token": "x", "chat_id": "1"})
    validate_channel("discord", {"webhook_url": "https://discord.example/x"})
    validate_channel("webhook", {"url": "https://example.com/hook"})
    with pytest.raises(ValueError):
        validate_channel("telegram", {"bot_token": "x"})
    with pytest.raises(ValueError):
        validate_channel("unbekannt", {})
    with pytest.raises(ValueError):
        send_channel("ntfy", {}, "t", "b")


def test_send_channel_http_shapes():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ok, _ = send_channel("ntfy", {"topic": "mein-topic", "server": "https://ntfy.example"}, "Titel", "Text", client=client)
    assert ok
    assert seen[-1].url == httpx.URL("https://ntfy.example")
    assert json.loads(seen[-1].content)["topic"] == "mein-topic"

    ok, _ = send_channel(
        "telegram", {"bot_token": "123:abc", "chat_id": "42"}, "Titel", "Text", client=client
    )
    assert ok and "bot123:abc/sendMessage" in str(seen[-1].url)
    assert json.loads(seen[-1].content)["chat_id"] == "42"

    ok, _ = send_channel(
        "discord", {"webhook_url": "https://discord.example/webhook"}, "Titel", "Text", client=client
    )
    assert ok and "Titel" in json.loads(seen[-1].content)["content"]

    ok, _ = send_channel(
        "webhook",
        {"url": "https://hooks.example/x", "headers": {"X-Key": "abc"}},
        "Titel",
        "Text",
        client=client,
    )
    assert ok and seen[-1].headers["X-Key"] == "abc"
    assert json.loads(seen[-1].content)["title"] == "Titel"

    failing = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    ok, message = send_channel("webhook", {"url": "https://hooks.example/x"}, "T", "B", client=failing)
    assert ok is False and "500" in message
    client.close()
    failing.close()


def test_dispatch_alert_stores_and_sends(db):
    secret = b"z" * 32
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO alert_channels(name, channel_type, config_encrypted, enabled, created_at, updated_at) "
            "VALUES('Hook', 'webhook', ?, 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (encrypt_config({"url": "https://hooks.example/x"}, secret),),
        )
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = dispatch_alert(db, secret, "Titel", "Nachricht", alert_type="test", client=client)
    assert result["alert_id"]
    assert result["sent"][0]["ok"] is True
    assert len(seen) == 1
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM alerts WHERE id=?", (result["alert_id"],)).fetchone()
        assert row["title"] == "Titel"
    client.close()

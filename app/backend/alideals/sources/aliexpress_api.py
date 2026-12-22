"""Offizieller AliExpress-API-Adapter (Affiliate/Open Platform).

Zugang muss bei AliExpress beantragt werden. Ohne Credentials bleibt der Client
deaktiviert; Capture und manuelle Eingabe funktionieren unabhängig davon.
Die Feldnamen der API unterscheiden sich je nach Vertrag/Version – der Adapter
normalisiert flexibel und protokolliert Rohdaten.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from ..db import get_setting, set_setting
from ..notify import encrypt_config, decrypt_config
from . import urls

DEFAULT_API_BASE = "https://api-sg.aliexpress.com/sync"
SETTING_KEY = "aliexpress_credentials_enc"


class ApiNotConfigured(RuntimeError):
    pass


class ApiError(RuntimeError):
    pass


def _mask(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "•••"
    return value[:4] + "…" + value[-2:]


def save_credentials(
    conn: sqlite3.Connection, secret_key: bytes, data: dict[str, Any]
) -> dict[str, Any]:
    if data.get("clear"):
        conn.execute("DELETE FROM settings WHERE key=?", (SETTING_KEY,))
        set_setting(conn, "api_configured", False)
        return {"configured": False}
    existing: dict[str, Any] = {}
    raw_old = conn.execute("SELECT value FROM settings WHERE key=?", (SETTING_KEY,)).fetchone()
    if raw_old:
        try:
            existing = decrypt_config(json.loads(raw_old["value"]), secret_key)
        except Exception:
            existing = {}
    app_key = str(data.get("app_key") or existing.get("app_key") or "").strip()
    app_secret = str(data.get("app_secret") or existing.get("app_secret") or "").strip()
    if not app_key or not app_secret:
        raise ValueError("app_key und app_secret sind erforderlich")
    config = {
        "app_key": app_key,
        "app_secret": app_secret,
        "access_token": str(data.get("access_token") or existing.get("access_token") or "").strip(),
        "refresh_token": str(data.get("refresh_token") or existing.get("refresh_token") or "").strip(),
        "tracking_id": str(data.get("tracking_id") or existing.get("tracking_id") or "alideals").strip(),
        "region": str(data.get("region") or existing.get("region") or "de").strip(),
        "currency": "EUR",
        "api_base": str(data.get("api_base") or existing.get("api_base") or DEFAULT_API_BASE).strip(),
        "sign_mode": str(data.get("sign_mode") or existing.get("sign_mode") or "hmac_sha256").strip(),
        "product_query_method": str(
            data.get("product_query_method")
            or existing.get("product_query_method")
            or "aliexpress.affiliate.product.query"
        ).strip(),
        "hot_product_method": str(
            data.get("hot_product_method")
            or existing.get("hot_product_method")
            or "aliexpress.affiliate.hotproduct.query"
        ).strip(),
        "product_detail_method": str(
            data.get("product_detail_method")
            or existing.get("product_detail_method")
            or "aliexpress.affiliate.productdetail.get"
        ).strip(),
    }
    set_setting(conn, SETTING_KEY, encrypt_config(config, secret_key))
    set_setting(conn, "api_configured", True)
    return {"configured": True, "app_key": _mask(app_key), "tracking_id": config["tracking_id"]}


def load_credentials(conn: sqlite3.Connection, secret_key: bytes) -> dict[str, Any] | None:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (SETTING_KEY,)).fetchone()
    if row is None:
        return None
    try:
        config = decrypt_config(json.loads(row["value"]), secret_key)
    except Exception:
        return None
    return config if config.get("app_key") and config.get("app_secret") else None


def credentials_summary(config: dict[str, Any] | None) -> dict[str, Any]:
    if not config:
        return {"configured": False, "fields": []}
    return {
        "configured": True,
        "app_key": _mask(config.get("app_key")),
        "has_access_token": bool(config.get("access_token")),
        "tracking_id": config.get("tracking_id"),
        "region": config.get("region"),
        "api_base": config.get("api_base"),
        "sign_mode": config.get("sign_mode"),
    }


def sign_request(params: dict[str, Any], app_secret: str, mode: str = "hmac_sha256") -> str:
    """Signiert Parameter; unterstützt gängige TOP-Varianten (sha256/md5)."""
    filtered = {k: v for k, v in params.items() if k != "sign" and v is not None and v != ""}
    body = "".join(f"{key}{filtered[key]}" for key in sorted(filtered))
    method = str(filtered.get("method") or "")
    if mode == "md5":
        return hashlib.md5(f"{app_secret}{body}{app_secret}".encode("utf-8")).hexdigest().upper()
    if mode == "hmac_sha256_method":
        return hmac.new(
            app_secret.encode("utf-8"), f"{method}{body}".encode("utf-8"), hashlib.sha256
        ).hexdigest().upper()
    if mode == "hmac_sha256_amp":
        return hmac.new(
            f"{app_secret}&".encode("utf-8"), body.encode("utf-8"), hashlib.sha256
        ).hexdigest().upper()
    return hmac.new(
        app_secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).hexdigest().upper()


def _first(data: dict[str, Any], keys: list[str], default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return default


def _float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _rating(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, str) and "%" in value:
        return round(_float(value.replace("%", "").strip()) / 20.0, 2)
    return _float(value, None)  # type: ignore[arg-type]


def _infer_warehouse(raw: dict[str, Any]) -> str:
    fields = " ".join(
        str(raw.get(key) or "")
        for key in (
            "ship_from_country",
            "ship_from",
            "warehouse",
            "logistics_desc",
            "delivery_days",
            "product_shipment",
            "shipping_origin",
        )
    ).lower()
    eu_markers = (
        "european warehouse", "eu warehouse", "spain", "spanien", "poland", "polen",
        "czech", "tschechien", "france", "frankreich", "germany", "deutschland",
        "italy", "italien", "netherlands", "niederlande", "ship_from_country\": \"es",
    )
    if any(marker in fields for marker in eu_markers):
        return "EU"
    country = str(raw.get("ship_from_country") or "").strip().upper()
    if country in {"ES", "PL", "CZ", "FR", "DE", "IT", "NL"}:
        return "EU"
    return "CN"


def normalize_product(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ApiError("Unerwartetes Produktformat der API")
    detail_url = str(
        _first(raw, ["product_detail_url", "productDetailUrl", "detail_url", "url"], "") or ""
    )
    item_id = str(_first(raw, ["product_id", "productId", "item_id", "itemId", "id"], "") or "")
    if not item_id and detail_url:
        item_id = urls.extract_item_id(detail_url) or ""
    if not item_id:
        raise ApiError("Produkt ohne Item-ID in API-Antwort")
    url = detail_url if urls.is_aliexpress_url(detail_url) else f"https://www.aliexpress.com/item/{item_id}.html"
    title = str(_first(raw, ["product_title", "title", "subject"], "") or "").strip()
    if not title:
        raise ApiError(f"Produkt {item_id} ohne Titel")
    price = _float(
        _first(raw, ["target_sale_price", "sale_price", "app_sale_price", "min_price", "price"], 0)
    )
    original = _first(
        raw, ["target_original_price", "original_price", "list_price", "market_price"], None
    )
    image = _first(raw, ["product_main_image_url", "main_image_url", "image_url"], None)
    if not image:
        images = raw.get("product_small_image_urls") or raw.get("product_small_image_urls")
        if isinstance(images, list) and images:
            image = images[0]
    ali_cat_parts = [
        str(raw.get(key) or "").strip()
        for key in ("first_level_category_name", "second_level_category_name")
        if raw.get(key)
    ]
    if not ali_cat_parts:
        ali_cat_parts = [str(raw.get("category_name") or "").strip()]
    ali_category = " > ".join(part for part in ali_cat_parts if part) or None
    seller = str(_first(raw, ["shop_name", "store_name", "seller_name"], "") or "").strip()
    shipping = _float(
        _first(raw, ["shipping_fee", "logistics_fee", "freight", "shipping_cost"], 0), 0.0
    )
    return {
        "item_id": item_id,
        "url": url,
        "title": title,
        "price": price,
        "original_price": _float(original, None) if original is not None else None,  # type: ignore[arg-type]
        "shipping": shipping,
        "coins_discount": 0.0,
        "coupon_discount": 0.0,
        "currency": "EUR",
        "warehouse": _infer_warehouse(raw),
        "vat_included": False,
        "seller": seller,
        "rating": _rating(_first(raw, ["evaluate_rate", "rating", "review_rating"], None)),
        "orders": _int(_first(raw, ["lastest_volume", "latest_volume", "orders", "trade_count"], None)),
        "image_url": image,
        "ali_category": ali_category,
        "category": None,
        "raw": raw,
        "affiliate_link": raw.get("promotion_link") or raw.get("promotionLink"),
    }


class AliExpressClient:
    def __init__(
        self,
        credentials: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
        timeout: float = 25.0,
        retries: int = 2,
    ) -> None:
        if not credentials or not credentials.get("app_key") or not credentials.get("app_secret"):
            raise ApiNotConfigured("AliExpress-API ist nicht konfiguriert (App-Key/Secret fehlen).")
        self.credentials = dict(credentials)
        self.api_base = str(credentials.get("api_base") or DEFAULT_API_BASE)
        self.timeout = timeout
        self.retries = retries
        self.transport = transport

    def _system_params(self, method: str) -> dict[str, Any]:
        sign_mode = self.credentials.get("sign_mode") or "hmac_sha256"
        params: dict[str, Any] = {
            "method": method,
            "app_key": self.credentials["app_key"],
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "format": "json",
            "v": "2.0",
            "sign_method": "md5" if sign_mode == "md5" else "sha256",
            "partner_id": "alideals",
        }
        if self.credentials.get("access_token"):
            params["access_token"] = self.credentials["access_token"]
            params["session"] = self.credentials["access_token"]
        return params

    def _request(self, method: str, params: dict[str, Any]) -> Any:
        full = self._system_params(method)
        full.update({k: v for k, v in params.items() if v is not None and v != ""})
        full["sign"] = sign_request(
            full, self.credentials["app_secret"], self.credentials.get("sign_mode") or "hmac_sha256"
        )
        last_error: Exception | None = None
        client_kwargs: dict[str, Any] = {"timeout": self.timeout}
        if self.transport is not None:
            client_kwargs["transport"] = self.transport
        with httpx.Client(**client_kwargs) as client:
            for attempt in range(self.retries + 1):
                try:
                    response = client.post(self.api_base, data=full)
                except httpx.HTTPError as exc:
                    last_error = exc
                    if attempt < self.retries:
                        time.sleep(0.5 * (2**attempt))
                        continue
                    raise ApiError(f"Netzwerkfehler zur AliExpress-API: {exc}") from exc
                if response.status_code in {429, 500, 502, 503, 504} and attempt < self.retries:
                    time.sleep(0.5 * (2**attempt))
                    continue
                if response.status_code != 200:
                    raise ApiError(f"AliExpress-API HTTP {response.status_code}: {response.text[:300]}")
                try:
                    payload = response.json()
                except ValueError:
                    raise ApiError("AliExpress-API lieferte kein JSON") from None
                return self._unwrap(method, payload)
        raise ApiError(f"AliExpress-API nicht erreichbar: {last_error}")

    @staticmethod
    def _unwrap(method: str, payload: dict[str, Any]) -> Any:
        if not isinstance(payload, dict):
            raise ApiError("Unerwartete API-Antwort")
        if "error_response" in payload:
            err = payload["error_response"]
            msg = err.get("msg") or err.get("sub_msg") or err.get("message") or "Unbekannter Fehler"
            raise ApiError(f"AliExpress-API-Fehler: {msg}")
        key = method.replace(".", "_") + "_response"
        body = payload.get(key, payload)
        if isinstance(body, dict) and "resp_result" in body:
            result = body["resp_result"]
            if str(result.get("resp_code")) not in {"200", "0", "None"}:
                raise ApiError(
                    f"AliExpress-API-Fehler {result.get('resp_code')}: {result.get('resp_msg') or ''}".strip()
                )
            return result.get("result")
        if isinstance(body, dict) and "result" in body:
            return body["result"]
        return body

    def _product_list(self, result: Any) -> list[dict[str, Any]]:
        if result is None:
            return []
        if isinstance(result, list):
            return [item for item in result if isinstance(item, dict)]
        if isinstance(result, dict):
            for key in ("products", "product", "items", "result", "list"):
                value = result.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
                if isinstance(value, dict):
                    for subkey in ("product", "products", "items"):
                        sub = value.get(subkey)
                        if isinstance(sub, list):
                            return [item for item in sub if isinstance(item, dict)]
            if "product_id" in result or "product_title" in result:
                return [result]
        return []

    def search_products(
        self,
        keywords: str = "",
        *,
        page: int = 1,
        page_size: int = 20,
        category_id: str | None = None,
        sort: str | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
    ) -> list[dict[str, Any]]:
        method = str(
            self.credentials.get("product_query_method") or "aliexpress.affiliate.product.query"
        )
        params: dict[str, Any] = {
            "keywords": keywords,
            "page_no": page,
            "page_size": max(1, min(page_size, 50)),
            "target_currency": "EUR",
            "target_language": "DE",
            "ship_to_country": "DE",
            "tracking_id": self.credentials.get("tracking_id") or "alideals",
        }
        if category_id:
            params["category_ids"] = category_id
        if sort:
            params["sort"] = sort
        if min_price is not None:
            params["min_sale_price"] = min_price
        if max_price is not None:
            params["max_sale_price"] = max_price
        result = self._request(method, params)
        return [normalize_product(item) for item in self._product_list(result)]

    def hot_products(
        self, keywords: str = "", *, page: int = 1, page_size: int = 20
    ) -> list[dict[str, Any]]:
        method = str(
            self.credentials.get("hot_product_method") or "aliexpress.affiliate.hotproduct.query"
        )
        params = {
            "keywords": keywords,
            "page_no": page,
            "page_size": max(1, min(page_size, 50)),
            "target_currency": "EUR",
            "target_language": "DE",
            "ship_to_country": "DE",
            "tracking_id": self.credentials.get("tracking_id") or "alideals",
        }
        result = self._request(method, params)
        return [normalize_product(item) for item in self._product_list(result)]

    def product_details(self, item_ids: list[str]) -> list[dict[str, Any]]:
        if not item_ids:
            return []
        method = str(
            self.credentials.get("product_detail_method") or "aliexpress.affiliate.productdetail.get"
        )
        result = self._request(
            method,
            {
                "product_ids": ",".join(str(i) for i in item_ids),
                "target_currency": "EUR",
                "target_language": "DE",
                "ship_to_country": "DE",
                "tracking_id": self.credentials.get("tracking_id") or "alideals",
            },
        )
        return [normalize_product(item) for item in self._product_list(result)]

    def test_connection(self) -> dict[str, Any]:
        products = self.search_products("usb c kabel", page_size=1)
        return {"ok": True, "sample_count": len(products), "sample_title": products[0]["title"] if products else None}

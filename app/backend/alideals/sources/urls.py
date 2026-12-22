"""AliExpress-URLs prüfen und Item-IDs extrahieren."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qs, urlparse

ALLOWED_SUFFIXES = ("aliexpress.com", "aliexpress.us", "aliexpress.ru")
ITEM_PATH_RE = re.compile(r"/(?:item|i)/(\d{6,})\.html", re.IGNORECASE)
QUERY_ITEM_KEYS = ("productId", "product_id", "itemId", "item_id")


def normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    return raw


def is_aliexpress_host(host: str) -> bool:
    host = (host or "").lower().strip(".")
    return any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_SUFFIXES)


def is_aliexpress_url(url: str) -> bool:
    try:
        parsed = urlparse(normalize_url(url))
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and is_aliexpress_host(parsed.netloc.split("@")[-1].split(":")[0])


def extract_item_id(url: str) -> str | None:
    normalized = normalize_url(url)
    match = ITEM_PATH_RE.search(normalized)
    if match:
        return match.group(1)
    try:
        parsed = urlparse(normalized)
    except ValueError:
        return None
    query = parse_qs(parsed.query)
    for key in QUERY_ITEM_KEYS:
        values = query.get(key)
        if values and values[0].isdigit() and len(values[0]) >= 6:
            return values[0]
    return None


def is_short_link(url: str) -> bool:
    try:
        host = urlparse(normalize_url(url)).netloc.lower().split(":")[0]
    except ValueError:
        return False
    return host.startswith("a.aliexpress.") or host.startswith("s.click.aliexpress.")


def canonical_key(url: str, item_id: str | None = None) -> str:
    item = item_id or extract_item_id(url)
    if item:
        return item
    normalized = normalize_url(url).split("?")[0].rstrip("/")
    return "url:" + hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]


def validate_aliexpress_url(url: str) -> str:
    normalized = normalize_url(url)
    if not is_aliexpress_url(normalized):
        raise ValueError("Nur AliExpress-URLs werden akzeptiert.")
    return normalized

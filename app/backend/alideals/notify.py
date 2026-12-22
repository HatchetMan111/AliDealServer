"""Benachrichtigungen (ntfy, Telegram, Discord, Webhook) + verschlüsselte Kanal-Konfiguration."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken

from .db import Database, now_iso

CHANNEL_TYPES = {"ntfy", "telegram", "discord", "webhook"}


def _fernet(secret_key: bytes) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(secret_key).digest())
    return Fernet(key)


def encrypt_config(config: dict[str, Any], secret_key: bytes) -> str:
    raw = json.dumps(config, ensure_ascii=False).encode("utf-8")
    return _fernet(secret_key).encrypt(raw).decode("ascii")


def decrypt_config(token: str, secret_key: bytes) -> dict[str, Any]:
    try:
        raw = _fernet(secret_key).decrypt(token.encode("ascii"))
    except (InvalidToken, ValueError, TypeError) as exc:
        raise ValueError("Kanal-Konfiguration konnte nicht entschlüsselt werden") from None
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Ungültige Kanal-Konfiguration")
    return value


def validate_channel(channel_type: str, config: dict[str, Any]) -> None:
    if channel_type not in CHANNEL_TYPES:
        raise ValueError(f"Unbekannter Kanal-Typ: {channel_type!r}")
    if not isinstance(config, dict):
        raise ValueError("config muss ein Objekt sein")
    if channel_type == "ntfy":
        if not config.get("topic") and not config.get("url"):
            raise ValueError("ntfy braucht topic oder url")
    elif channel_type == "telegram":
        if not config.get("bot_token") or not config.get("chat_id"):
            raise ValueError("Telegram braucht bot_token und chat_id")
    elif channel_type == "discord":
        if not config.get("webhook_url"):
            raise ValueError("Discord braucht webhook_url")
    elif channel_type == "webhook":
        if not str(config.get("url") or "").startswith(("http://", "https://")):
            raise ValueError("Webhook braucht eine http(s)-URL")


def mask_config(channel_type: str, config: dict[str, Any]) -> dict[str, Any]:
    hidden_keys = {"bot_token", "webhook_url", "url", "token", "topic"}
    masked: dict[str, Any] = {}
    for key, value in config.items():
        if key in hidden_keys and isinstance(value, str) and value:
            masked[key] = "•••"
        else:
            masked[key] = value
    return masked


def send_channel(
    channel_type: str,
    config: dict[str, Any],
    title: str,
    body: str,
    client: httpx.Client | None = None,
) -> tuple[bool, str]:
    """Sendet eine Nachricht. Wirft nicht; gibt (ok, meldung) zurück."""
    validate_channel(channel_type, config)
    own_client = client is None
    http = client or httpx.Client(timeout=10.0)
    try:
        if channel_type == "ntfy":
            if config.get("topic"):
                server = str(config.get("server") or "https://ntfy.sh").rstrip("/")
                response = http.post(
                    server,
                    json={"topic": config["topic"], "title": title, "message": body},
                )
            else:
                response = http.post(str(config["url"]), content=f"{title}\n\n{body}".encode("utf-8"))
        elif channel_type == "telegram":
            token = str(config["bot_token"])
            response = http.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": str(config["chat_id"]), "text": f"{title}\n\n{body}"},
            )
        elif channel_type == "discord":
            response = http.post(
                str(config["webhook_url"]),
                json={"content": f"**{title}**\n{body}"[:1900]},
            )
        else:
            headers = config.get("headers") if isinstance(config.get("headers"), dict) else {}
            response = http.post(
                str(config["url"]),
                json={"title": title, "body": body},
                headers={str(k): str(v) for k, v in headers.items()},
            )
        if 200 <= response.status_code < 300:
            return True, "gesendet"
        return False, f"HTTP {response.status_code}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        if own_client:
            http.close()


def dispatch_alert(
    db: Database,
    secret_key: bytes,
    title: str,
    body: str,
    alert_type: str = "info",
    product_id: int | None = None,
    job_id: int | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Legt den Alert immer in der UI ab und sendet ihn an aktive Kanäle."""
    with db.connection() as conn:
        cur = conn.execute(
            "INSERT INTO alerts(product_id, job_id, alert_type, title, body, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (product_id, job_id, alert_type, title, body[:3000], now_iso()),
        )
        alert_id = int(cur.lastrowid)
        channels = conn.execute(
            "SELECT * FROM alert_channels WHERE enabled=1 ORDER BY id"
        ).fetchall()

    results: list[dict[str, Any]] = []
    for channel in channels:
        try:
            config = decrypt_config(channel["config_encrypted"], secret_key)
        except ValueError as exc:
            results.append({"channel": channel["name"], "ok": False, "message": str(exc)})
            continue
        ok, message = send_channel(
            channel["channel_type"], config, title, body, client=client
        )
        results.append({"channel": channel["name"], "ok": ok, "message": message})
    return {"alert_id": alert_id, "sent": results}

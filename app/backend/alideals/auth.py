"""Single-Admin-Auth: PBKDF2, HMAC-Session-Cookie, CSRF, Capture-Tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from .config import Settings
from .db import now_iso

PBKDF2_ITERATIONS = 240_000
SESSION_TTL_SECONDS = 30 * 24 * 3600
SESSION_COOKIE = "alideals_session"
CSRF_COOKIE = "alideals_csrf"


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, digest = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        expected = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt),
            int(iterations),
        ).hex()
        return hmac.compare_digest(expected, digest)
    except (ValueError, TypeError):
        return False


def load_or_create_secret(path: Path) -> bytes:
    if path.exists():
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            return bytes.fromhex(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    path.write_text(key.hex() + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


def make_session_token(username: str, secret: bytes, ttl: int = SESSION_TTL_SECONDS) -> str:
    issued = int(time.time())
    nonce = secrets.token_hex(8)
    payload = f"{username}|{issued}|{nonce}"
    signature = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}|{signature}"


def verify_session_token(token: str, secret: bytes, ttl: int = SESSION_TTL_SECONDS) -> str | None:
    try:
        username, issued_raw, nonce, signature = token.split("|", 3)
        issued = int(issued_raw)
    except (ValueError, AttributeError):
        return None
    if issued > int(time.time()) + 60 or int(time.time()) - issued > ttl:
        return None
    payload = f"{username}|{issued_raw}|{nonce}"
    expected = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    if not username or not nonce:
        return None
    return username


def ensure_admin(conn: sqlite3.Connection, settings: Settings) -> str | None:
    """Legt den Admin beim ersten Start an. Gibt das Klartext-Passwort nur dann zurück."""
    row = conn.execute("SELECT id FROM users WHERE username=?", (settings.admin_user,)).fetchone()
    if row is not None:
        return None
    password = settings.admin_password.strip()
    if not password:
        password = secrets.token_urlsafe(18)
        fallback = settings.data_dir / "admin-password.txt"
        try:
            fallback.parent.mkdir(parents=True, exist_ok=True)
            fallback.write_text(password + "\n", encoding="utf-8")
            fallback.chmod(0o600)
        except OSError:
            pass
    conn.execute(
        "INSERT INTO users(username, password_hash, created_at) VALUES(?, ?, ?)",
        (settings.admin_user, hash_password(password), now_iso()),
    )
    return password


def change_admin_password(conn: sqlite3.Connection, username: str, new_password: str) -> None:
    conn.execute(
        "UPDATE users SET password_hash=? WHERE username=?",
        (hash_password(new_password), username),
    )


def hash_capture_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_capture_token(conn: sqlite3.Connection, name: str) -> tuple[int, str]:
    raw = "adc_" + secrets.token_urlsafe(32)
    prefix = raw[:10]
    cur = conn.execute(
        "INSERT INTO capture_tokens(name, prefix, token_hash, created_at) VALUES(?, ?, ?, ?)",
        (name.strip() or "Erweiterung", prefix, hash_capture_token(raw), now_iso()),
    )
    return int(cur.lastrowid), raw


def verify_capture_token(conn: sqlite3.Connection, token: str) -> dict[str, Any] | None:
    if not token or not token.startswith("adc_"):
        return None
    row = conn.execute(
        "SELECT * FROM capture_tokens WHERE token_hash=? AND revoked_at IS NULL",
        (hash_capture_token(token),),
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "UPDATE capture_tokens SET last_used_at=? WHERE id=?",
        (now_iso(), row["id"]),
    )
    return dict(row)

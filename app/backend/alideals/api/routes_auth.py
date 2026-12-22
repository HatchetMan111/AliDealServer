"""Login, Logout und Session-Status."""

from __future__ import annotations

import secrets
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from ..auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    make_session_token,
    verify_password,
    verify_session_token,
)
from .deps import get_state

router = APIRouter(prefix="/api/auth", tags=["auth"])

_FAILURES: dict[str, tuple[int, float]] = {}
_MAX_FAILURES = 8
_WINDOW_SECONDS = 300


class LoginIn(BaseModel):
    username: str
    password: str


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _check_rate_limit(key: str) -> None:
    count, window_start = _FAILURES.get(key, (0, 0.0))
    if time.time() - window_start > _WINDOW_SECONDS:
        _FAILURES.pop(key, None)
        return
    if count >= _MAX_FAILURES:
        raise HTTPException(status_code=429, detail="Zu viele Fehlversuche – bitte 5 Minuten warten.")


def _record_failure(key: str) -> None:
    count, window_start = _FAILURES.get(key, (0, time.time()))
    if time.time() - window_start > _WINDOW_SECONDS:
        count, window_start = 0, time.time()
    _FAILURES[key] = (count + 1, window_start)


@router.post("/login")
def login(data: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    key = _client_key(request)
    _check_rate_limit(key)
    state = get_state(request)
    with state.db.connection() as conn:
        row = conn.execute(
            "SELECT username, password_hash FROM users WHERE username=?", (data.username.strip(),)
        ).fetchone()
    if row is None or not verify_password(data.password, row["password_hash"]):
        _record_failure(key)
        raise HTTPException(status_code=401, detail="Benutzername oder Passwort falsch")
    _FAILURES.pop(key, None)
    token = make_session_token(row["username"], state.secret_key, SESSION_TTL_SECONDS)
    csrf = secrets.token_urlsafe(24)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=SESSION_TTL_SECONDS,
        httponly=False,
        samesite="lax",
        path="/",
    )
    return {"ok": True, "username": row["username"], "csrf_token": csrf}


@router.post("/logout")
def logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(request: Request) -> dict[str, Any]:
    state = get_state(request)
    token = request.cookies.get(SESSION_COOKIE)
    username = verify_session_token(token, state.secret_key) if token else None
    if not username:
        return {"authenticated": False}
    with state.db.connection() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
    if row is None:
        return {"authenticated": False}
    return {"authenticated": True, "username": username}

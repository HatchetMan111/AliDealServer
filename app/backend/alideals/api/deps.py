"""Gemeinsame Abhängigkeiten: AppState, Auth, Engine, API-Client."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from fastapi import HTTPException, Request

from ..auth import SESSION_COOKIE, verify_capture_token, verify_session_token
from ..config import Settings
from ..db import Database
from ..duty.engine import DutyEngine
from ..scheduler import Scheduler
from ..sources.aliexpress_api import AliExpressClient, load_credentials


@dataclass
class AppState:
    settings: Settings
    db: Database
    secret_key: bytes
    scheduler: Scheduler
    api_client_override: Any = None
    api_client_factory: Callable[[], AliExpressClient | None] | None = None
    background_tasks: set[Any] = field(default_factory=set)
    _engine: DutyEngine | None = field(default=None, repr=False)

    def engine(self) -> DutyEngine:
        if self._engine is not None:
            return self._engine
        with self.db.connection() as conn:
            return DutyEngine.from_connection(conn)

    def invalidate_engine(self) -> None:
        self._engine = None

    def api_client(self) -> AliExpressClient | None:
        if self.api_client_override is not None:
            return self.api_client_override
        if self.api_client_factory is not None:
            return self.api_client_factory()
        with self.db.connection() as conn:
            creds = load_credentials(conn, self.secret_key)
        if not creds:
            return None
        return AliExpressClient(creds)


def get_state(request: Request) -> AppState:
    return request.app.state.alideals


def require_user(request: Request) -> str:
    state = get_state(request)
    token = request.cookies.get(SESSION_COOKIE)
    username = verify_session_token(token, state.secret_key) if token else None
    if not username:
        raise HTTPException(status_code=401, detail="Nicht angemeldet")
    with state.db.connection() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Benutzer nicht gefunden")
    return username


def require_capture_token(request: Request) -> dict[str, Any]:
    state = get_state(request)
    raw = request.headers.get("X-Capture-Token") or ""
    with state.db.connection() as conn:
        token = verify_capture_token(conn, raw)
    if token is None:
        raise HTTPException(status_code=401, detail="Ungültiger oder widerrufener Capture-Token")
    return token

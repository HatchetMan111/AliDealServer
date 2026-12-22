"""Einstellungen: API-Zugang, Benachrichtigungskanäle, Capture-Tokens, Extension-Download."""

from __future__ import annotations

import asyncio
import io
import os
import zipfile
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..auth import create_capture_token
from ..db import now_iso
from ..notify import (
    CHANNEL_TYPES,
    decrypt_config,
    encrypt_config,
    mask_config,
    send_channel,
    validate_channel,
)
from ..sources.aliexpress_api import (
    ApiError,
    ApiNotConfigured,
    credentials_summary,
    load_credentials,
    save_credentials,
)
from .deps import AppState, get_state, require_user

router = APIRouter(prefix="/api", tags=["settings"], dependencies=[Depends(require_user)])


class ApiCredentialsIn(BaseModel):
    app_key: Optional[str] = None
    app_secret: Optional[str] = None
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    tracking_id: Optional[str] = None
    region: Optional[str] = None
    api_base: Optional[str] = None
    sign_mode: Optional[str] = None
    clear: bool = False


class ChannelIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    channel_type: str
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class ChannelPatch(BaseModel):
    name: Optional[str] = None
    config: Optional[dict[str, Any]] = None
    enabled: Optional[bool] = None


class CaptureTokenIn(BaseModel):
    name: str = Field(default="Chrome-Erweiterung", max_length=120)


def _extension_dir() -> Path:
    return Path(os.environ.get("ALIDEALS_EXTENSION_DIR", "/opt/alideals/extension"))


def _channel_out(row: dict[str, Any], secret_key: bytes) -> dict[str, Any]:
    item = dict(row)
    try:
        config = decrypt_config(item.pop("config_encrypted"), secret_key)
        item["config_masked"] = mask_config(item["channel_type"], config)
        item["configured"] = True
    except ValueError:
        item["config_masked"] = {}
        item["configured"] = False
    item["enabled"] = bool(item.get("enabled"))
    return item


@router.get("/settings")
def settings_overview(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        api = credentials_summary(load_credentials(conn, state.secret_key))
        channel_rows = [
            dict(row) for row in conn.execute("SELECT * FROM alert_channels ORDER BY id").fetchall()
        ]
        tokens = [
            dict(row)
            for row in conn.execute(
                "SELECT id, name, prefix, created_at, last_used_at, revoked_at "
                "FROM capture_tokens ORDER BY id DESC"
            ).fetchall()
        ]
    ext_dir = _extension_dir()
    return {
        "api": api,
        "channels": [_channel_out(row, state.secret_key) for row in channel_rows],
        "capture_tokens": tokens,
        "channel_types": sorted(CHANNEL_TYPES),
        "extension_available": (ext_dir / "manifest.json").exists(),
        "extension_install_hint": "chrome://extensions → Entwicklermodus → „Entpackte Erweiterung laden“ → extension-Ordner.",
        "duty_note": (
            "Zollwerte sind Schätzungen und im Zoll-Optimierer editierbar. "
            "Maßgeblich sind die aktuellen Regelungen der Zollbehörde."
        ),
    }


@router.put("/settings/api")
def settings_api_save(
    data: ApiCredentialsIn, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    try:
        with state.db.connection() as conn:
            saved = save_credentials(conn, state.secret_key, data.model_dump())
            creds = load_credentials(conn, state.secret_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"saved": saved, "api": credentials_summary(creds)}


@router.post("/settings/api/test")
async def settings_api_test(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        creds = load_credentials(conn, state.secret_key)
    if not creds:
        return {"ok": False, "error": "Keine API-Zugangsdaten gespeichert."}
    from ..sources.aliexpress_api import AliExpressClient

    try:
        client = AliExpressClient(creds)
        result = await asyncio.to_thread(client.test_connection)
        return {"ok": True, **result}
    except (ApiNotConfigured, ApiError) as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@router.get("/settings/channels")
def channels_list(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        rows = [
            dict(row) for row in conn.execute("SELECT * FROM alert_channels ORDER BY id").fetchall()
        ]
    return {"items": [_channel_out(row, state.secret_key) for row in rows]}


@router.post("/settings/channels")
def channel_create(data: ChannelIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        validate_channel(data.channel_type, data.config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    now = now_iso()
    encrypted = encrypt_config(data.config, state.secret_key)
    with state.db.connection() as conn:
        cur = conn.execute(
            """INSERT INTO alert_channels(name, channel_type, config_encrypted, enabled, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?)""",
            (data.name.strip(), data.channel_type, encrypted, 1 if data.enabled else 0, now, now),
        )
        row = conn.execute("SELECT * FROM alert_channels WHERE id=?", (cur.lastrowid,)).fetchone()
    return _channel_out(dict(row), state.secret_key)


@router.patch("/settings/channels/{channel_id}")
def channel_patch(
    channel_id: int, data: ChannelPatch, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    changes = data.model_dump(exclude_unset=True)
    with state.db.connection() as conn:
        row = conn.execute("SELECT * FROM alert_channels WHERE id=?", (channel_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Kanal nicht gefunden")
        updates: list[str] = []
        params: list[Any] = []
        if "name" in changes and changes["name"]:
            updates.append("name=?")
            params.append(str(changes["name"]).strip()[:120])
        if "enabled" in changes and changes["enabled"] is not None:
            updates.append("enabled=?")
            params.append(1 if changes["enabled"] else 0)
        if "config" in changes and changes["config"] is not None:
            try:
                validate_channel(row["channel_type"], changes["config"])
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            updates.append("config_encrypted=?")
            params.append(encrypt_config(changes["config"], state.secret_key))
        if updates:
            updates.append("updated_at=?")
            params.append(now_iso())
            params.append(channel_id)
            conn.execute(
                f"UPDATE alert_channels SET {', '.join(updates)} WHERE id=?", tuple(params)
            )
        updated = conn.execute("SELECT * FROM alert_channels WHERE id=?", (channel_id,)).fetchone()
    return _channel_out(dict(updated), state.secret_key)


@router.delete("/settings/channels/{channel_id}")
def channel_delete(channel_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        cur = conn.execute("DELETE FROM alert_channels WHERE id=?", (channel_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Kanal nicht gefunden")
    return {"ok": True}


@router.post("/settings/channels/{channel_id}/test")
async def channel_test(channel_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        row = conn.execute("SELECT * FROM alert_channels WHERE id=?", (channel_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Kanal nicht gefunden")
    try:
        config = decrypt_config(row["config_encrypted"], state.secret_key)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    ok, message = await asyncio.to_thread(
        send_channel,
        row["channel_type"],
        config,
        "AliDeals Testnachricht",
        "Dies ist ein Test der Benachrichtigungseinrichtung.",
    )
    return {"ok": ok, "message": message}


@router.get("/settings/capture-tokens")
def capture_tokens_list(state: AppState = Depends(get_state)) -> dict[str, Any]:
    rows = state.db.fetch_all(
        "SELECT id, name, prefix, created_at, last_used_at, revoked_at FROM capture_tokens ORDER BY id DESC"
    )
    return {"items": rows}


@router.post("/settings/capture-tokens")
def capture_token_create(
    data: CaptureTokenIn, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    with state.db.connection() as conn:
        token_id, raw = create_capture_token(conn, data.name)
    return {
        "id": token_id,
        "name": data.name,
        "token": raw,
        "hint": "Der Token wird nur einmal angezeigt. Jetzt in der Erweiterung eintragen.",
    }


@router.delete("/settings/capture-tokens/{token_id}")
def capture_token_revoke(token_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        cur = conn.execute(
            "UPDATE capture_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
            (now_iso(), token_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Token nicht gefunden oder bereits widerrufen")
    return {"ok": True}


@router.get("/extension.zip")
def extension_download() -> StreamingResponse:
    ext_dir = _extension_dir()
    if not (ext_dir / "manifest.json").exists():
        raise HTTPException(status_code=404, detail="Erweiterung nicht gefunden")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(ext_dir.rglob("*")):
            if path.is_file():
                archive.write(path, str(path.relative_to(ext_dir)))
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="alideals-extension.zip"'},
    )

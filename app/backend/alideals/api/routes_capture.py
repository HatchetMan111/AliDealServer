"""Capture-Endpunkt für die Chrome-Erweiterung (Token-Auth)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from ..services.deals import find_alternatives, product_payload
from ..sources.capture import CaptureIn, store_capture
from .deps import AppState, get_state, require_capture_token

router = APIRouter(prefix="/api/v1", tags=["capture"])


@router.get("/capture/status")
def capture_status(token: dict[str, Any] = Depends(require_capture_token)) -> dict[str, Any]:
    return {"ok": True, "token_name": token["name"], "prefix": token["prefix"]}


@router.post("/capture")
def capture(
    data: CaptureIn,
    include_alternatives: bool = Query(default=True),
    state: AppState = Depends(get_state),
    token: dict[str, Any] = Depends(require_capture_token),
) -> dict[str, Any]:
    try:
        result = store_capture(state.db, state.engine(), data, source="extension")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    engine = state.engine()
    summary = product_payload(
        state.db, engine, result["product"], include_history=True, history_limit=30
    )
    alternatives: list[dict[str, Any]] = []
    alternatives_error: str | None = None
    if include_alternatives:
        try:
            alt = find_alternatives(
                state.db, engine, result["product"]["id"], api_client=state.api_client(), limit=5
            )
            alternatives = alt["alternatives"]
            alternatives_error = alt.get("api_error")
        except Exception as exc:
            alternatives_error = f"{type(exc).__name__}: {exc}"
    return {
        **result,
        "summary": summary,
        "alternatives": alternatives,
        "alternatives_error": alternatives_error,
        "captured_by": token["name"],
    }

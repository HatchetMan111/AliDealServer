"""Produkte, manuelles Capture, Alternativen, Watchlist und Alerts."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..db import now_iso
from ..services.deals import find_alternatives, list_products, product_payload
from ..services.watches import add_watch
from ..sources.capture import CaptureIn, store_capture
from .deps import AppState, get_state, require_user

router = APIRouter(prefix="/api", tags=["products"], dependencies=[Depends(require_user)])


class WatchIn(BaseModel):
    product_id: int
    target_landed_cost: Optional[float] = None
    notify_drop_pct: float = 5.0
    all_time_low: bool = True
    note: Optional[str] = None


class WatchPatch(BaseModel):
    target_landed_cost: Optional[float] = None
    notify_drop_pct: Optional[float] = None
    all_time_low: Optional[bool] = None
    enabled: Optional[bool] = None
    note: Optional[str] = None


def _require_product(state: AppState, product_id: int) -> dict[str, Any]:
    with state.db.connection() as conn:
        row = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Produkt nicht gefunden")
    return dict(row)


@router.get("/products")
def products(
    q: str | None = Query(default=None),
    category: str | None = Query(default=None),
    warehouse: str | None = Query(default=None),
    max_landed: float | None = Query(default=None, ge=0),
    min_score: float | None = Query(default=None, ge=0, le=100),
    watched: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=300),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    items = list_products(
        state.db,
        state.engine(),
        query=q,
        category=category,
        warehouse=warehouse,
        max_landed=max_landed,
        min_score=min_score,
        watched_only=watched,
        limit=limit,
    )
    return {"items": items, "count": len(items)}


@router.post("/products")
def create_product(data: CaptureIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        result = store_capture(state.db, state.engine(), data, source="manual")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    summary = product_payload(
        state.db, state.engine(), result["product"], include_history=True, history_limit=30
    )
    return {**result, "summary": summary}


@router.get("/products/{product_id}")
def product_detail(product_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    product = _require_product(state, product_id)
    return product_payload(state.db, state.engine(), product)


@router.delete("/products/{product_id}")
def delete_product(product_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_product(state, product_id)
    with state.db.connection() as conn:
        conn.execute("DELETE FROM products WHERE id=?", (product_id,))
    return {"ok": True}


@router.get("/products/{product_id}/history")
def product_history(product_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_product(state, product_id)
    with state.db.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM price_snapshots WHERE product_id=? ORDER BY observed_at",
            (product_id,),
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.get("/products/{product_id}/alternatives")
def product_alternatives(
    product_id: int,
    limit: int = Query(default=10, ge=1, le=30),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    try:
        return find_alternatives(
            state.db, state.engine(), product_id, api_client=state.api_client(), limit=limit
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/watchlist")
def watchlist(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        rows = conn.execute(
            """SELECT p.* FROM products p JOIN watch_items w ON w.product_id = p.id
               ORDER BY w.updated_at DESC"""
        ).fetchall()
    engine = state.engine()
    items = [
        product_payload(state.db, engine, dict(row), include_history=True, history_limit=30)
        for row in rows
    ]
    return {"items": items, "count": len(items)}


@router.post("/watchlist")
def watchlist_add(data: WatchIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_product(state, data.product_id)
    with state.db.connection() as conn:
        try:
            add_watch(
                conn,
                data.product_id,
                target_landed_cost=data.target_landed_cost,
                notify_drop_pct=data.notify_drop_pct,
                all_time_low=data.all_time_low,
                note=data.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    product = _require_product(state, data.product_id)
    return product_payload(state.db, state.engine(), product)


@router.patch("/watchlist/{product_id}")
def watchlist_patch(
    product_id: int, data: WatchPatch, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    _require_product(state, product_id)
    changes = data.model_dump(exclude_unset=True)
    with state.db.connection() as conn:
        row = conn.execute(
            "SELECT * FROM watch_items WHERE product_id=?", (product_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Watchlist-Eintrag nicht gefunden")
        updates: list[str] = []
        params: list[Any] = []
        if "target_landed_cost" in changes:
            value = changes["target_landed_cost"]
            if value is not None and float(value) < 0:
                raise HTTPException(status_code=400, detail="Zielpreis darf nicht negativ sein")
            updates.append("target_landed_cost=?")
            params.append(value)
        if "notify_drop_pct" in changes and changes["notify_drop_pct"] is not None:
            updates.append("notify_drop_pct=?")
            params.append(max(0.0, float(changes["notify_drop_pct"])))
        if "all_time_low" in changes and changes["all_time_low"] is not None:
            updates.append("all_time_low=?")
            params.append(1 if changes["all_time_low"] else 0)
        if "enabled" in changes and changes["enabled"] is not None:
            updates.append("enabled=?")
            params.append(1 if changes["enabled"] else 0)
        if "note" in changes:
            updates.append("note=?")
            params.append(changes["note"])
        if updates:
            updates.append("updated_at=?")
            params.append(now_iso())
            params.append(product_id)
            conn.execute(
                f"UPDATE watch_items SET {', '.join(updates)} WHERE product_id=?",
                tuple(params),
            )
    product = _require_product(state, product_id)
    return product_payload(state.db, state.engine(), product)


@router.delete("/watchlist/{product_id}")
def watchlist_delete(product_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        conn.execute("DELETE FROM watch_items WHERE product_id=?", (product_id,))
    return {"ok": True}


@router.get("/alerts")
def alerts(
    limit: int = Query(default=50, ge=1, le=200),
    unread_only: bool = Query(default=False),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    sql = "SELECT * FROM alerts"
    if unread_only:
        sql += " WHERE read=0"
    sql += " ORDER BY id DESC LIMIT ?"
    rows = state.db.fetch_all(sql, (limit,))
    return {"items": rows, "count": len(rows)}


@router.post("/alerts/{alert_id}/read")
def alert_read(alert_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        cur = conn.execute("UPDATE alerts SET read=1 WHERE id=?", (alert_id,))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Alert nicht gefunden")
    return {"ok": True}


@router.post("/alerts/read-all")
def alerts_read_all(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        conn.execute("UPDATE alerts SET read=1 WHERE read=0")
    return {"ok": True}

"""Warenkorb, Zollrechner und Zoll-Optimierer."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import now_iso
from ..duty.engine import DutyEngine
from ..duty.optimizer import DutyOptimizer
from ..services.deals import best_offer
from .deps import AppState, get_state, require_user

router = APIRouter(prefix="/api", tags=["basket"], dependencies=[Depends(require_user)])


class BasketIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class BasketItemIn(BaseModel):
    product_id: Optional[int] = None
    offer_id: Optional[int] = None
    title: Optional[str] = None
    unit_price: Optional[float] = Field(default=None, ge=0)
    quantity: int = Field(default=1, ge=1, le=999)
    shipping: Optional[float] = Field(default=None, ge=0)
    coins_discount: Optional[float] = Field(default=None, ge=0)
    coupon_discount: Optional[float] = Field(default=None, ge=0)
    category: Optional[str] = None
    warehouse: Optional[str] = None
    vat_included: Optional[bool] = None
    note: Optional[str] = None


class BasketItemPatch(BaseModel):
    title: Optional[str] = None
    unit_price: Optional[float] = Field(default=None, ge=0)
    quantity: Optional[int] = Field(default=None, ge=1, le=999)
    shipping: Optional[float] = Field(default=None, ge=0)
    coins_discount: Optional[float] = Field(default=None, ge=0)
    coupon_discount: Optional[float] = Field(default=None, ge=0)
    category: Optional[str] = None
    warehouse: Optional[str] = None
    vat_included: Optional[bool] = None
    note: Optional[str] = None


class DutyCalcIn(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)
    date: Optional[str] = None


def engine_items(item_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": row["id"],
            "title": row["title"],
            "unit_price": row["unit_price"],
            "quantity": row["quantity"],
            "shipping": row["shipping"],
            "coins_discount": row["coins_discount"],
            "coupon_discount": row["coupon_discount"],
            "category": row["category"],
            "warehouse": row["warehouse"],
            "vat_included": bool(row["vat_included"]),
        }
        for row in item_rows
    ]


def _get_basket(conn: sqlite3.Connection, basket_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM baskets WHERE id=?", (basket_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Warenkorb nicht gefunden")
    return dict(row)


def _basket_detail(state: AppState, basket_id: int) -> dict[str, Any]:
    with state.db.connection() as conn:
        basket = _get_basket(conn, basket_id)
        items = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM basket_items WHERE basket_id=? ORDER BY id", (basket_id,)
            ).fetchall()
        ]
    engine = state.engine()
    calc = DutyOptimizer(engine).optimize(engine_items(items))
    return {"basket": basket, "items": items, "calculation": calc}


def _validate_category(engine: DutyEngine, category: str | None) -> None:
    if category and category not in engine.categories:
        raise HTTPException(status_code=400, detail=f"Unbekannte Warenart: {category!r}")


@router.get("/baskets")
def baskets(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM baskets ORDER BY id").fetchall()]
    result = []
    for basket in rows:
        detail = _basket_detail(state, basket["id"])
        result.append(
            {
                **basket,
                "item_count": len(detail["items"]),
                "landed_cost": detail["calculation"]["totals"]["landed_cost"],
            }
        )
    return {"items": result}


@router.post("/baskets")
def create_basket(data: BasketIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    now = now_iso()
    with state.db.connection() as conn:
        cur = conn.execute(
            "INSERT INTO baskets(name, created_at, updated_at) VALUES(?, ?, ?)",
            (data.name.strip(), now, now),
        )
        basket_id = int(cur.lastrowid)
    return _basket_detail(state, basket_id)


@router.get("/baskets/{basket_id}")
def get_basket(basket_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    return _basket_detail(state, basket_id)


@router.patch("/baskets/{basket_id}")
def rename_basket(
    basket_id: int, data: BasketIn, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    with state.db.connection() as conn:
        _get_basket(conn, basket_id)
        conn.execute(
            "UPDATE baskets SET name=?, updated_at=? WHERE id=?",
            (data.name.strip(), now_iso(), basket_id),
        )
    return _basket_detail(state, basket_id)


@router.delete("/baskets/{basket_id}")
def delete_basket(basket_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        _get_basket(conn, basket_id)
        conn.execute("DELETE FROM baskets WHERE id=?", (basket_id,))
    return {"ok": True}


@router.post("/baskets/{basket_id}/items")
def add_basket_item(
    basket_id: int, data: BasketItemIn, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    provided = data.model_dump(exclude_unset=True)
    engine = state.engine()
    with state.db.connection() as conn:
        _get_basket(conn, basket_id)
        values: dict[str, Any] = {
            "product_id": data.product_id,
            "offer_id": data.offer_id,
            "title": data.title,
            "unit_price": data.unit_price,
            "quantity": data.quantity,
            "shipping": data.shipping,
            "coins_discount": data.coins_discount,
            "coupon_discount": data.coupon_discount,
            "category": data.category,
            "warehouse": data.warehouse,
            "vat_included": data.vat_included,
            "note": data.note,
        }
        if data.product_id is not None:
            product_row = conn.execute(
                "SELECT * FROM products WHERE id=?", (data.product_id,)
            ).fetchone()
            if product_row is None:
                raise HTTPException(status_code=404, detail="Produkt nicht gefunden")
            product = dict(product_row)
            offer: dict[str, Any] | None
            if data.offer_id is not None:
                offer_row = conn.execute(
                    "SELECT * FROM offers WHERE id=? AND product_id=?",
                    (data.offer_id, data.product_id),
                ).fetchone()
                if offer_row is None:
                    raise HTTPException(status_code=404, detail="Angebot nicht gefunden")
                offer = dict(offer_row)
            else:
                offer, _ = best_offer(conn, engine, product)
            if offer is None:
                raise HTTPException(status_code=400, detail="Produkt hat kein Angebot")
            values["title"] = data.title or product["title"]
            values["category"] = data.category or product["category"]
            values["warehouse"] = data.warehouse or offer["warehouse"]
            values["unit_price"] = (
                data.unit_price if "unit_price" in provided else offer["price"]
            )
            values["shipping"] = data.shipping if "shipping" in provided else offer["shipping"]
            values["coins_discount"] = (
                data.coins_discount if "coins_discount" in provided else offer["coins_discount"]
            )
            values["coupon_discount"] = (
                data.coupon_discount if "coupon_discount" in provided else offer["coupon_discount"]
            )
            values["vat_included"] = (
                data.vat_included if "vat_included" in provided else bool(offer["vat_included"])
            )
            values["offer_id"] = offer["id"]
        else:
            if not values["title"]:
                raise HTTPException(status_code=400, detail="Titel oder product_id erforderlich")
            if values["unit_price"] is None:
                raise HTTPException(status_code=400, detail="unit_price oder product_id erforderlich")
            values["category"] = values["category"] or "other"
            values["warehouse"] = (
                "EU" if str(values["warehouse"] or "CN").upper().startswith("EU") else "CN"
            )
            values["shipping"] = values["shipping"] or 0.0
            values["coins_discount"] = values["coins_discount"] or 0.0
            values["coupon_discount"] = values["coupon_discount"] or 0.0
            values["vat_included"] = bool(values["vat_included"])
        values["warehouse"] = (
            "EU" if str(values["warehouse"] or "CN").upper().startswith("EU") else "CN"
        )
        _validate_category(engine, values["category"])
        cur = conn.execute(
            """INSERT INTO basket_items(basket_id, product_id, offer_id, title, unit_price,
                   quantity, shipping, coins_discount, coupon_discount, category, warehouse,
                   vat_included, note, created_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                basket_id,
                values["product_id"],
                values["offer_id"],
                str(values["title"]).strip()[:500],
                float(values["unit_price"]),
                int(values["quantity"]),
                float(values["shipping"] or 0),
                float(values["coins_discount"] or 0),
                float(values["coupon_discount"] or 0),
                values["category"],
                values["warehouse"],
                1 if values["vat_included"] else 0,
                values["note"],
                now_iso(),
            ),
        )
        conn.execute("UPDATE baskets SET updated_at=? WHERE id=?", (now_iso(), basket_id))
        item_id = int(cur.lastrowid)
    detail = _basket_detail(state, basket_id)
    detail["added_item_id"] = item_id
    return detail


@router.patch("/baskets/{basket_id}/items/{item_id}")
def patch_basket_item(
    basket_id: int,
    item_id: int,
    data: BasketItemPatch,
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    changes = data.model_dump(exclude_unset=True)
    engine = state.engine()
    if "category" in changes:
        _validate_category(engine, changes["category"])
    allowed = {
        "title", "unit_price", "quantity", "shipping", "coins_discount",
        "coupon_discount", "category", "warehouse", "vat_included", "note",
    }
    with state.db.connection() as conn:
        _get_basket(conn, basket_id)
        row = conn.execute(
            "SELECT * FROM basket_items WHERE id=? AND basket_id=?", (item_id, basket_id)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Position nicht gefunden")
        updates: list[str] = []
        params: list[Any] = []
        for key, value in changes.items():
            if key not in allowed:
                continue
            if key == "vat_included":
                value = 1 if value else 0
            if key == "warehouse" and value is not None:
                value = "EU" if str(value).upper().startswith("EU") else "CN"
            if key == "title" and value is not None:
                value = str(value).strip()[:500]
            updates.append(f"{key}=?")
            params.append(value)
        if updates:
            params.append(item_id)
            conn.execute(
                f"UPDATE basket_items SET {', '.join(updates)} WHERE id=?",
                tuple(params),
            )
            conn.execute("UPDATE baskets SET updated_at=? WHERE id=?", (now_iso(), basket_id))
    return _basket_detail(state, basket_id)


@router.delete("/baskets/{basket_id}/items/{item_id}")
def delete_basket_item(
    basket_id: int, item_id: int, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    with state.db.connection() as conn:
        _get_basket(conn, basket_id)
        cur = conn.execute(
            "DELETE FROM basket_items WHERE id=? AND basket_id=?", (item_id, basket_id)
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Position nicht gefunden")
        conn.execute("UPDATE baskets SET updated_at=? WHERE id=?", (now_iso(), basket_id))
    return _basket_detail(state, basket_id)


@router.get("/baskets/{basket_id}/optimize")
def optimize_basket(basket_id: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    return _basket_detail(state, basket_id)["calculation"]


@router.post("/duty/calculate")
def duty_calculate(data: DutyCalcIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        return state.engine().calculate(data.items, on_date=data.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/duty/optimize")
def duty_optimize(data: DutyCalcIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        return DutyOptimizer(state.engine()).optimize(data.items, on_date=data.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/duty/categories")
def duty_categories(state: AppState = Depends(get_state)) -> dict[str, Any]:
    with state.db.connection() as conn:
        profile = conn.execute("SELECT * FROM duty_profiles WHERE country='DE'").fetchone()
        categories = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM duty_categories WHERE profile_id=? ORDER BY id",
                (profile["id"],),
            ).fetchall()
        ]
        rules = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM duty_rules WHERE profile_id=? ORDER BY valid_from",
                (profile["id"],),
            ).fetchall()
        ]
    return {"profile": dict(profile), "categories": categories, "rules": rules}


class CategoryPatch(BaseModel):
    label: Optional[str] = None
    keywords: Optional[str] = None
    duty_rate: Optional[float] = Field(default=None, ge=0, le=100)
    vat_rate: Optional[float] = Field(default=None, ge=0, le=100)


@router.patch("/duty/categories/{code}")
def duty_category_patch(
    code: str, data: CategoryPatch, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    changes = data.model_dump(exclude_unset=True)
    with state.db.connection() as conn:
        row = conn.execute(
            "SELECT * FROM duty_categories WHERE profile_id=(SELECT id FROM duty_profiles WHERE country='DE') AND code=?",
            (code,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Warenart nicht gefunden")
        updates = [f"{key}=?" for key in changes if key in {"label", "keywords", "duty_rate", "vat_rate"}]
        params = [changes[key] for key in changes if key in {"label", "keywords", "duty_rate", "vat_rate"}]
        if updates:
            params.append(row["id"])
            conn.execute(
                f"UPDATE duty_categories SET {', '.join(updates)} WHERE id=?", tuple(params)
            )
        updated = conn.execute("SELECT * FROM duty_categories WHERE id=?", (row["id"],)).fetchone()
    state.invalidate_engine()
    return dict(updated)


class RulePatch(BaseModel):
    threshold: Optional[float] = Field(default=None, ge=0)
    low_flat_duty_per_category: Optional[float] = Field(default=None, ge=0)
    low_handling_per_category: Optional[float] = Field(default=None, ge=0)
    high_handling_per_category: Optional[float] = Field(default=None, ge=0)
    vat_standard: Optional[float] = Field(default=None, ge=0, le=100)
    vat_reduced: Optional[float] = Field(default=None, ge=0, le=100)
    ioss_threshold: Optional[float] = Field(default=None, ge=0)
    source_url: Optional[str] = None
    notes: Optional[str] = None


@router.patch("/duty/rules/{rule_id}")
def duty_rule_patch(
    rule_id: int, data: RulePatch, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    changes = data.model_dump(exclude_unset=True)
    allowed = {
        "threshold", "low_flat_duty_per_category", "low_handling_per_category",
        "high_handling_per_category", "vat_standard", "vat_reduced", "ioss_threshold",
        "source_url", "notes",
    }
    with state.db.connection() as conn:
        row = conn.execute("SELECT * FROM duty_rules WHERE id=?", (rule_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Zollregel nicht gefunden")
        keys = [key for key in changes if key in allowed]
        if keys:
            conn.execute(
                f"UPDATE duty_rules SET {', '.join(f'{key}=?' for key in keys)} WHERE id=?",
                tuple(changes[key] for key in keys) + (rule_id,),
            )
        updated = conn.execute("SELECT * FROM duty_rules WHERE id=?", (rule_id,)).fetchone()
    state.invalidate_engine()
    return dict(updated)

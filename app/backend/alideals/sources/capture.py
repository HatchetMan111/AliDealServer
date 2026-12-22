"""Capture-Payload (Erweiterung oder manuell) validieren und speichern."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from ..db import Database
from ..duty.engine import DutyEngine
from ..services.catalog import upsert_product_with_offer
from . import urls


class CaptureIn(BaseModel):
    url: str
    title: str = Field(min_length=1, max_length=500)
    price: float = Field(ge=0)
    original_price: Optional[float] = Field(default=None, ge=0)
    shipping: float = Field(default=0, ge=0)
    coins_discount: float = Field(default=0, ge=0)
    coupon_discount: float = Field(default=0, ge=0)
    coupon_code: Optional[str] = None
    currency: str = "EUR"
    warehouse: str = "CN"
    vat_included: bool = False
    seller: str = ""
    rating: Optional[float] = None
    orders: Optional[int] = None
    stock: Optional[int] = None
    delivery_days: Optional[str] = None
    image_url: Optional[str] = None
    ali_category: Optional[str] = None
    category: Optional[str] = None
    brand: Optional[str] = None
    gtin: Optional[str] = None
    specs: Optional[str] = None
    bundle: Any = None
    raw: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Titel darf nicht leer sein")
        return value

    @field_validator("currency")
    @classmethod
    def currency_eur(cls, value: str) -> str:
        normalized = (value or "EUR").strip().upper()
        if normalized != "EUR":
            raise ValueError("Nur EUR-Preise werden unterstützt")
        return normalized

    @field_validator("warehouse")
    @classmethod
    def warehouse_normalize(cls, value: str) -> str:
        return "EU" if str(value or "CN").strip().upper().startswith("EU") else "CN"


def capture_to_data(model: CaptureIn) -> dict[str, Any]:
    url = urls.validate_aliexpress_url(model.url)
    item_id = urls.extract_item_id(url)
    if not item_id:
        if urls.is_short_link(url):
            raise ValueError(
                "Kurzlink erkannt. Bitte die AliExpress-Produktseite öffnen und von dort erfassen."
            )
        raise ValueError("Keine AliExpress-Item-ID in der URL gefunden.")
    data = model.model_dump()
    data["url"] = url
    data["item_id"] = item_id
    return data


def store_capture(
    db: Database,
    engine: DutyEngine,
    payload: dict[str, Any] | CaptureIn,
    source: str = "manual",
) -> dict[str, Any]:
    try:
        model = payload if isinstance(payload, CaptureIn) else CaptureIn.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(f"Ungültige Capture-Daten: {exc.errors()[0].get('msg', 'Validierung fehlgeschlagen')}") from None
    data = capture_to_data(model)
    with db.connection() as conn:
        result = upsert_product_with_offer(conn, engine, data, source=source)
    result["source"] = source
    return result

"""Zoll-/Einfuhrkosten-Engine mit versionierten Regeln je Stichtag."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable

from .rules import today

CENT = Decimal("0.01")
ZERO = Decimal("0")


def dec(value: Any, default: str = "0") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ValueError(f"Ungültige Zahl: {value!r}") from None


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def q(value: Decimal) -> float:
    return float(money(value))


def iso_date(value: Any) -> date:
    if value is None:
        return today()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ValueError(f"Ungültiges Datum: {value!r}") from None


def is_eu_warehouse(value: Any) -> bool:
    raw = str(value or "CN").strip().upper()
    if raw in {"EU", "EU-LAGER", "EU WAREHOUSE", "ES", "PL", "CZ", "FR", "DE", "IT", "NL"}:
        return True
    return raw.startswith("EU/") or raw.startswith("EU-") or raw.startswith("EU ")


def allocate(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Verteilt einen Betrag centgenau; der Rest landet auf der letzten Position."""
    if not weights:
        return []
    total = money(total)
    weight_sum = sum(weights, ZERO)
    if weight_sum <= ZERO:
        weights = [Decimal("1") for _ in weights]
        weight_sum = Decimal(len(weights))
    result: list[Decimal] = []
    assigned = ZERO
    last_index = len(weights) - 1
    for index, weight in enumerate(weights):
        if index == last_index:
            part = total - assigned
        else:
            part = money(total * weight / weight_sum)
            assigned += part
        result.append(part)
    return result


@dataclass(frozen=True)
class RegimeRule:
    id: int
    profile_id: int
    name: str
    valid_from: date
    valid_to: date | None
    threshold: Decimal
    low_flat_duty_per_category: Decimal
    low_handling_per_category: Decimal
    high_handling_per_category: Decimal
    vat_standard: Decimal
    vat_reduced: Decimal
    ioss_threshold: Decimal
    source_url: str | None
    notes: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "valid_from": self.valid_from.isoformat(),
            "valid_to": self.valid_to.isoformat() if self.valid_to else None,
            "threshold": q(self.threshold),
            "low_flat_duty_per_category": q(self.low_flat_duty_per_category),
            "low_handling_per_category": q(self.low_handling_per_category),
            "high_handling_per_category": q(self.high_handling_per_category),
            "vat_standard": float(self.vat_standard),
            "vat_reduced": float(self.vat_reduced),
            "ioss_threshold": q(self.ioss_threshold),
            "source_url": self.source_url,
            "notes": self.notes,
        }


@dataclass(frozen=True)
class DutyCategory:
    code: str
    label: str
    keywords: str
    duty_rate: Decimal
    vat_rate: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "label": self.label,
            "keywords": self.keywords,
            "duty_rate": float(self.duty_rate),
            "vat_rate": float(self.vat_rate),
        }


def _rule_from_row(row: sqlite3.Row) -> RegimeRule:
    return RegimeRule(
        id=int(row["id"]),
        profile_id=int(row["profile_id"]),
        name=row["name"],
        valid_from=iso_date(row["valid_from"]),
        valid_to=iso_date(row["valid_to"]) if row["valid_to"] else None,
        threshold=dec(row["threshold"]),
        low_flat_duty_per_category=dec(row["low_flat_duty_per_category"]),
        low_handling_per_category=dec(row["low_handling_per_category"]),
        high_handling_per_category=dec(row["high_handling_per_category"]),
        vat_standard=dec(row["vat_standard"]),
        vat_reduced=dec(row["vat_reduced"]),
        ioss_threshold=dec(row["ioss_threshold"]),
        source_url=row["source_url"],
        notes=row["notes"],
    )


class DutyEngine:
    def __init__(
        self,
        profile: dict[str, Any],
        rules: list[RegimeRule],
        categories: list[DutyCategory],
    ) -> None:
        self.profile = profile
        self.rules = sorted(rules, key=lambda r: r.valid_from)
        self.categories = {cat.code: cat for cat in categories}
        self.category_order = [cat.code for cat in categories]

    @classmethod
    def from_connection(
        cls, conn: sqlite3.Connection, country: str = "DE"
    ) -> "DutyEngine":
        profile_row = conn.execute(
            "SELECT * FROM duty_profiles WHERE country=?", (country,)
        ).fetchone()
        if profile_row is None:
            raise ValueError(f"Zollprofil {country!r} nicht gefunden")
        rule_rows = conn.execute(
            "SELECT * FROM duty_rules WHERE profile_id=? ORDER BY valid_from",
            (profile_row["id"],),
        ).fetchall()
        cat_rows = conn.execute(
            "SELECT * FROM duty_categories WHERE profile_id=? ORDER BY id",
            (profile_row["id"],),
        ).fetchall()
        rules = [_rule_from_row(row) for row in rule_rows]
        categories = [
            DutyCategory(
                code=row["code"],
                label=row["label"],
                keywords=row["keywords"] or "",
                duty_rate=dec(row["duty_rate"]),
                vat_rate=dec(row["vat_rate"]),
            )
            for row in cat_rows
        ]
        return cls(dict(profile_row), rules, categories)

    def rule_for(self, on_date: Any = None) -> RegimeRule:
        day = iso_date(on_date)
        if not self.rules:
            raise ValueError("Keine Zollregeln hinterlegt")
        for rule in self.rules:
            if rule.valid_from <= day and (rule.valid_to is None or day <= rule.valid_to):
                return rule
        before = [rule for rule in self.rules if rule.valid_from <= day]
        if before:
            return before[-1]
        return self.rules[0]

    def category_for(self, code: str | None) -> DutyCategory:
        if code and code in self.categories:
            return self.categories[code]
        return self.categories.get(
            "other",
            DutyCategory("other", "Sonstiges", "", Decimal("0"), Decimal("19")),
        )

    def guess_category(self, title: str, ali_category: str = "") -> str:
        haystack = f"{title or ''} {ali_category or ''}".lower()
        best_code = "other"
        best_score = 0
        for cat in self.categories.values():
            if cat.code == "other":
                continue
            tokens = [tok.strip() for tok in cat.keywords.replace(",", " ").split() if tok.strip()]
            score = sum(1 for token in tokens if token in haystack)
            if score > best_score:
                best_score = score
                best_code = cat.code
        return best_code

    def calculate(self, items: Iterable[dict[str, Any]], on_date: Any = None) -> dict[str, Any]:
        rule = self.rule_for(on_date)
        raw_items = list(items)
        warnings: list[str] = []
        unknown_categories: set[str] = set()

        prepared: list[dict[str, Any]] = []
        for idx, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                raise ValueError("Positionen müssen Objekte sein")
            title = str(raw.get("title") or f"Artikel {idx + 1}").strip()
            code = str(raw.get("category") or "other").strip().lower()
            if code not in self.categories:
                unknown_categories.add(code)
                code = "other"
            cat = self.category_for(code)
            vat_rate = cat.vat_rate if cat.vat_rate > 0 else rule.vat_standard
            vat_rate = vat_rate / Decimal("100")
            unit_price = dec(raw.get("unit_price"), "0")
            if unit_price < 0:
                raise ValueError("Preis darf nicht negativ sein")
            try:
                qty = int(raw.get("quantity", 1) or 1)
            except (TypeError, ValueError):
                raise ValueError("Menge muss eine ganze Zahl sein") from None
            if qty < 1:
                raise ValueError("Menge muss mindestens 1 sein")
            shipping = max(ZERO, dec(raw.get("shipping"), "0"))
            coins = max(ZERO, dec(raw.get("coins_discount"), "0"))
            coupon = max(ZERO, dec(raw.get("coupon_discount"), "0"))
            vat_included = bool(raw.get("vat_included", False))
            warehouse = "EU" if is_eu_warehouse(raw.get("warehouse")) else "CN"

            line_before = unit_price * qty
            discount = min(line_before, coins + coupon)
            line_paid = line_before - discount
            if vat_included:
                net_goods = line_paid / (Decimal("1") + vat_rate)
                included_vat = line_paid - net_goods
                shipping_net = shipping / (Decimal("1") + vat_rate)
            else:
                net_goods = line_paid
                included_vat = ZERO
                shipping_net = shipping

            prepared.append(
                {
                    "id": raw.get("id"),
                    "title": title,
                    "category": code,
                    "category_label": cat.label,
                    "warehouse": warehouse,
                    "quantity": qty,
                    "unit_price": unit_price,
                    "line_before": line_before,
                    "discount": discount,
                    "line_paid": line_paid,
                    "shipping": shipping,
                    "shipping_net": shipping_net,
                    "net_goods": net_goods,
                    "vat_rate": vat_rate,
                    "vat_included": vat_included,
                    "included_vat": included_vat,
                    "duty_rate": cat.duty_rate,
                }
            )

        cn_items = [item for item in prepared if item["warehouse"] == "CN"]
        eu_items = [item for item in prepared if item["warehouse"] == "EU"]
        consignment_net = sum((item["net_goods"] for item in cn_items), ZERO)
        if not cn_items:
            regime = "none"
        elif consignment_net <= rule.threshold:
            regime = "low"
        else:
            regime = "high"

        # EU-Positionen: kein Einfuhrzoll, aber ggf. offene Umsatzsteuer.
        for item in eu_items:
            item["duty"] = ZERO
            item["handling"] = ZERO
            item["vat_due"] = ZERO if item["vat_included"] else money(
                (item["net_goods"] + item["shipping_net"]) * item["vat_rate"]
            )
            item["landed_cost"] = money(
                item["line_paid"] + item["shipping"] + item["vat_due"]
            )

        category_rows: list[dict[str, Any]] = []

        if cn_items:
            grouped: dict[str, list[dict[str, Any]]] = {}
            for item in cn_items:
                grouped.setdefault(item["category"], []).append(item)

            for code, group in grouped.items():
                cat = self.category_for(code)
                cat_goods_net = sum((item["net_goods"] for item in group), ZERO)
                cat_shipping_net = sum((item["shipping_net"] for item in group), ZERO)
                duty_rate = cat.duty_rate if regime == "high" else ZERO
                if regime == "low":
                    fixed_duty = rule.low_flat_duty_per_category
                    var_duty = ZERO
                    handling_total = rule.low_handling_per_category
                else:
                    fixed_duty = ZERO
                    var_duty = (duty_rate / Decimal("100")) * (cat_goods_net + cat_shipping_net)
                    handling_total = rule.high_handling_per_category
                duty_total = fixed_duty + var_duty

                weights = [item["net_goods"] for item in group]
                duty_parts = allocate(duty_total, weights)
                handling_parts = allocate(handling_total, weights)

                cat_vat_due = ZERO
                for item, duty_part, handling_part in zip(group, duty_parts, handling_parts):
                    item["duty"] = duty_part
                    item["handling"] = handling_part
                    if item["vat_included"]:
                        item["vat_due"] = ZERO
                    else:
                        item["vat_due"] = money(
                            (item["net_goods"] + item["shipping_net"] + duty_part)
                            * item["vat_rate"]
                        )
                    cat_vat_due += item["vat_due"]
                    item["landed_cost"] = money(
                        item["line_paid"]
                        + item["shipping"]
                        + duty_part
                        + handling_part
                        + item["vat_due"]
                    )

                category_rows.append(
                    {
                        "code": code,
                        "label": cat.label,
                        "warehouse": "CN",
                        "item_count": len(group),
                        "quantity": sum(item["quantity"] for item in group),
                        "goods_net": q(cat_goods_net),
                        "goods_paid": q(sum((item["line_paid"] for item in group), ZERO)),
                        "shipping": q(sum((item["shipping"] for item in group), ZERO)),
                        "shipping_net": q(cat_shipping_net),
                        "duty": q(duty_total),
                        "handling": q(handling_total),
                        "vat_due": q(cat_vat_due),
                        "duty_rate": float(duty_rate),
                        "regime": regime,
                        "fee_charged": bool(
                            duty_total > ZERO or handling_total > ZERO
                        ),
                    }
                )

            if regime == "low" and len(grouped) > 1:
                warnings.append(
                    f"{len(grouped)} Warenarten im Paket: Der Pauschalzoll fällt je Warenart an "
                    f"({len(grouped)} × {q(rule.low_flat_duty_per_category + rule.low_handling_per_category)} €)."
                )
            if regime == "high":
                warnings.append(
                    f"Warenwert über {q(rule.threshold)} €: Es gilt der prozentuale Zollsatz je Warenart "
                    "(Schätzung, genaue HS-Einstufung durch den Zoll)."
                )
            if regime == "low" and rule.low_flat_duty_per_category + rule.low_handling_per_category > ZERO:
                warnings.append(
                    f"Kleinpaket-Regel: {q(rule.low_flat_duty_per_category)} € Zoll"
                    + (
                        f" + {q(rule.low_handling_per_category)} € Bearbeitung"
                        if rule.low_handling_per_category > ZERO
                        else ""
                    )
                    + " je Warenart und Paket."
                )
            if any(not item["vat_included"] for item in cn_items) and regime == "low":
                warnings.append(
                    "Einfuhrumsatzsteuer ist nicht als im Preis enthalten markiert. "
                    "Bei AliExpress mit IOSS ist sie meist im Checkout enthalten – Häkchen setzen, falls bezahlt."
                )
            if regime == "high" and any(item["vat_included"] for item in cn_items):
                warnings.append(
                    "IOSS gilt nur bis 150 €. Bei höherem Warenwert kann die Einfuhrumsatzsteuer "
                    "trotz „enthalten“-Markierung zusätzlich anfallen."
                )

        # EU-Zusammenfassung je Warenart (keine Einfuhrgebühren).
        eu_grouped: dict[str, list[dict[str, Any]]] = {}
        for item in eu_items:
            eu_grouped.setdefault(item["category"], []).append(item)
        for code, group in eu_grouped.items():
            cat = self.category_for(code)
            category_rows.append(
                {
                    "code": code,
                    "label": cat.label,
                    "warehouse": "EU",
                    "item_count": len(group),
                    "quantity": sum(item["quantity"] for item in group),
                    "goods_net": q(sum((item["net_goods"] for item in group), ZERO)),
                    "goods_paid": q(sum((item["line_paid"] for item in group), ZERO)),
                    "shipping": q(sum((item["shipping"] for item in group), ZERO)),
                    "shipping_net": q(sum((item["shipping_net"] for item in group), ZERO)),
                    "duty": 0.0,
                    "handling": 0.0,
                    "vat_due": q(sum((item["vat_due"] for item in group), ZERO)),
                    "duty_rate": 0.0,
                    "regime": "eu",
                    "fee_charged": False,
                }
            )

        total_before = sum((item["line_before"] for item in prepared), ZERO)
        total_discount = sum((item["discount"] for item in prepared), ZERO)
        total_goods = sum((item["line_paid"] for item in prepared), ZERO)
        total_shipping = sum((item["shipping"] for item in prepared), ZERO)
        total_duty = sum((item["duty"] for item in cn_items), ZERO)
        total_handling = sum((item["handling"] for item in cn_items), ZERO)
        total_vat_due = sum((item["vat_due"] for item in prepared), ZERO)
        total_included_vat = sum((item["included_vat"] for item in prepared), ZERO)
        landed = total_goods + total_shipping + total_duty + total_handling + total_vat_due

        for code in sorted(unknown_categories):
            warnings.append(f"Unbekannte Warenart „{code}“ – bitte im Zoll-Optimierer zuordnen.")

        def item_out(item: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": item["id"],
                "title": item["title"],
                "category": item["category"],
                "category_label": item["category_label"],
                "warehouse": item["warehouse"],
                "quantity": item["quantity"],
                "unit_price": q(item["unit_price"]),
                "line_before": q(item["line_before"]),
                "discount": q(item["discount"]),
                "line_paid": q(item["line_paid"]),
                "shipping": q(item["shipping"]),
                "goods_net": q(item["net_goods"]),
                "vat_rate": float(item["vat_rate"] * Decimal("100")),
                "vat_included": bool(item["vat_included"]),
                "included_vat": q(item["included_vat"]),
                "duty_rate": float(item["duty_rate"]),
                "duty": q(item["duty"]),
                "handling": q(item["handling"]),
                "vat_due": q(item["vat_due"]),
                "landed_cost": q(item["landed_cost"]),
            }

        return {
            "profile": {
                "country": self.profile.get("country", "DE"),
                "name": self.profile.get("name", "Deutschland"),
                "currency": self.profile.get("currency", "EUR"),
            },
            "as_of": iso_date(on_date).isoformat(),
            "rule": rule.to_dict(),
            "regime": regime,
            "threshold": q(rule.threshold),
            "fee_per_category": (
                q(rule.low_flat_duty_per_category + rule.low_handling_per_category)
                if regime == "low"
                else None
            ),
            "totals": {
                "goods_before_discount": q(total_before),
                "discounts": q(total_discount),
                "goods": q(total_goods),
                "shipping": q(total_shipping),
                "duty": q(total_duty),
                "handling": q(total_handling),
                "vat_due": q(total_vat_due),
                "vat_included": q(total_included_vat),
                "import_fees": q(total_duty + total_handling + total_vat_due),
                "landed_cost": q(landed),
            },
            "categories": category_rows,
            "items": [item_out(item) for item in prepared],
            "warnings": warnings,
            "assumptions": [
                "Schätzung, keine verbindliche Zoll-/Steuerauskunft. Maßgeblich sind HS-Code, "
                "Ursprungsland und die aktuellen Regelungen der Zollbehörde.",
                f"Warenwert für die {q(rule.threshold)}-€-Grenze: bezahlter Warenwert nach Coins/Coupon, "
                "bei enthaltener MwSt. netto gerechnet, ohne Versand.",
                "Bei enthaltener MwSt. (IOSS) wird keine Einfuhrumsatzsteuer doppelt addiert.",
                "EU-Lager: keine Einfuhrgebühren; MwSt. ist im Endkundenpreis enthalten.",
            ],
            "estimated": True,
        }

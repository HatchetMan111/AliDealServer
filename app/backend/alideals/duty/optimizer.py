"""Warenkorb-/Zoll-Optimierer: gleiche Warenarten bündeln, EU-Lager erkennen."""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
from typing import Any

from .engine import DutyEngine, ZERO, dec, money, q


class DutyOptimizer:
    def __init__(self, engine: DutyEngine) -> None:
        self.engine = engine

    def optimize(
        self, items: list[dict[str, Any]], on_date: Any = None
    ) -> dict[str, Any]:
        calculation = self.engine.calculate(items, on_date=on_date)
        rule = calculation["rule"]
        regime = calculation["regime"]
        total_fees = money(
            dec(calculation["totals"]["duty"]) + dec(calculation["totals"]["handling"])
        )

        opportunities: list[dict[str, Any]] = []
        suggestions: list[str] = []

        cn_categories: dict[str, list[dict[str, Any]]] = {}
        for item in calculation["items"]:
            if item["warehouse"] == "CN":
                cn_categories.setdefault(item["category"], []).append(item)

        for code, cat_items in cn_categories.items():
            units = sum(int(item["quantity"]) for item in cat_items)
            if regime == "low":
                per_category_fee = money(
                    dec(rule["low_flat_duty_per_category"])
                    + dec(rule["low_handling_per_category"])
                )
                bundle_saving = per_category_fee * max(0, units - 1)
            else:
                per_category_fee = money(dec(rule["high_handling_per_category"]))
                bundle_saving = per_category_fee * max(0, units - 1)

            # Grenzkosten eines weiteren Artikels derselben Warenart:
            # Differenz der Einfuhrgebühren, nicht des Warenwerts.
            marginal_fees = ZERO
            if cat_items:
                sample = cat_items[0]
                extra = {
                    "id": "marginal-check",
                    "title": sample["title"],
                    "unit_price": sample["unit_price"],
                    "quantity": 1,
                    "shipping": 0,
                    "coins_discount": 0,
                    "coupon_discount": 0,
                    "category": sample["category"],
                    "warehouse": "CN",
                    "vat_included": sample["vat_included"],
                }
                extended = list(items) + [extra]
                extended_calc = self.engine.calculate(extended, on_date=on_date)
                extended_fees = money(
                    dec(extended_calc["totals"]["duty"])
                    + dec(extended_calc["totals"]["handling"])
                )
                marginal_fees = max(ZERO, extended_fees - total_fees)

            opportunities.append(
                {
                    "category": code,
                    "label": cat_items[0]["category_label"],
                    "item_count": len(cat_items),
                    "units": units,
                    "fee_per_category": q(per_category_fee),
                    "bundle_saving_if_combining_units": q(bundle_saving),
                    "additional_same_category_import_fees": q(marginal_fees),
                }
            )
            if bundle_saving > ZERO:
                suggestions.append(
                    f"{cat_items[0]['category_label']}: {units} Teile in einer Bestellung bündeln "
                    f"spart gegenüber Einzelbestellungen bis zu {q(bundle_saving)} € Zoll/Gebühr."
                )
            if regime == "low" and marginal_fees > ZERO:
                suggestions.append(
                    f"Achtung: Ein weiterer Artikel der Warenart „{cat_items[0]['category_label']}“ "
                    f"überschreitet die {q(dec(rule['threshold']))}-€-Grenze. Dann gilt prozentualer Zoll "
                    f"(zusätzliche Einfuhrgebühren ca. {q(marginal_fees)} €)."
                )

        if regime == "high":
            fee_low = money(
                dec(rule["low_flat_duty_per_category"])
                + dec(rule["low_handling_per_category"])
            )
            suggestions.append(
                f"Der Warenwert liegt über {q(dec(rule['threshold']))} €. Es gilt prozentualer Zoll "
                f"({q(dec(calculation['totals']['duty']))} € statt pauschal). EU-Lager oder günstigere "
                "Variante prüfen; keine künstliche Aufteilung zur Zollvermeidung."
            )
        elif regime == "low" and len(cn_categories) > 1:
            suggestions.append(
                f"{len(cn_categories)} verschiedene Warenarten lösen je {q(dec(rule['low_flat_duty_per_category']) + dec(rule['low_handling_per_category']))} € aus. "
                "Artikel derselben Warenart bündeln; verschiedene Warenarten nicht künstlich aufteilen."
            )
        if regime == "none":
            suggestions.append("Alle Positionen kommen aus dem EU-Lager: kein Einfuhrzoll, keine Einfuhrumsatzsteuer.")
        elif any(item["warehouse"] == "EU" for item in calculation["items"]):
            suggestions.append("EU-Lager-Positionen sind von Einfuhrzoll und Einfuhrumsatzsteuer befreit.")
        if not any(item["vat_included"] for item in calculation["items"]) and regime != "none":
            suggestions.append(
                "Prüfe im AliExpress-Checkout, ob MwSt. (IOSS) enthalten ist. "
                "Falls ja, bei den Positionen „MwSt. enthalten“ aktivieren."
            )

        eu_items = [item for item in calculation["items"] if item["warehouse"] == "EU"]
        result = dict(calculation)
        result["optimizer"] = {
            "bundle_opportunities": opportunities,
            "suggestions": suggestions,
            "eu_warehouse_items": len(eu_items),
            "eu_warehouse_goods": q(sum((dec(item["line_paid"]) for item in eu_items), ZERO)),
            "policy_note": (
                "Es werden nur legale Bündelungen und Lager-/Angebotsvergleiche empfohlen. "
                "Künstliches Aufteilen einer Bestellung, falsche Warenwerte oder falsche Warenarten "
                "werden nicht unterstützt."
            ),
        }
        return result

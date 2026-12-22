from __future__ import annotations

from decimal import Decimal

import pytest

from alideals.duty.optimizer import DutyOptimizer

D_NOV = "2026-11-15"
D_AUG = "2026-08-15"
D_JUN = "2026-06-15"


def item(**overrides):
    data = {
        "title": "Testartikel",
        "unit_price": 20.0,
        "quantity": 1,
        "shipping": 0.0,
        "coins_discount": 0.0,
        "coupon_discount": 0.0,
        "category": "electronics",
        "warehouse": "CN",
        "vat_included": True,
    }
    data.update(overrides)
    return data


def test_low_regime_single_item_november_2026(engine):
    result = engine.calculate([item(unit_price=20.0, vat_included=True)], on_date=D_NOV)
    assert result["regime"] == "low"
    assert result["rule"]["low_flat_duty_per_category"] == 3.0
    assert result["rule"]["low_handling_per_category"] == 2.0
    assert result["fee_per_category"] == 5.0
    assert result["totals"]["duty"] == 3.0
    assert result["totals"]["handling"] == 2.0
    assert result["totals"]["vat_due"] == 0.0
    assert result["totals"]["vat_included"] == pytest.approx(3.19, abs=0.02)
    assert result["totals"]["landed_cost"] == 25.0


def test_same_category_fee_only_once(engine):
    result = engine.calculate(
        [item(unit_price=20.0), item(unit_price=30.0, title="Zweites Kabel")], on_date=D_NOV
    )
    assert result["regime"] == "low"
    assert result["totals"]["duty"] == 3.0
    assert result["totals"]["handling"] == 2.0
    assert result["totals"]["landed_cost"] == 55.0
    cn_cats = [c for c in result["categories"] if c["warehouse"] == "CN"]
    assert len(cn_cats) == 1
    assert cn_cats[0]["item_count"] == 2


def test_different_categories_fee_each(engine):
    result = engine.calculate(
        [
            item(unit_price=20.0, category="electronics"),
            item(unit_price=20.0, category="clothing", title="T-Shirt"),
        ],
        on_date=D_NOV,
    )
    assert result["regime"] == "low"
    assert result["totals"]["duty"] == 6.0
    assert result["totals"]["handling"] == 4.0
    assert result["totals"]["landed_cost"] == 50.0
    assert len([c for c in result["categories"] if c["warehouse"] == "CN"]) == 2
    assert any("Warenarten" in warning for warning in result["warnings"])


def test_eu_warehouse_has_no_import_fees(engine):
    result = engine.calculate(
        [item(unit_price=50.0, shipping=5.0, warehouse="EU", vat_included=True)], on_date=D_NOV
    )
    assert result["regime"] == "none"
    assert result["totals"]["duty"] == 0.0
    assert result["totals"]["handling"] == 0.0
    assert result["totals"]["vat_due"] == 0.0
    assert result["totals"]["landed_cost"] == 55.0


def test_mixed_eu_and_cn(engine):
    result = engine.calculate(
        [
            item(unit_price=30.0, warehouse="EU"),
            item(unit_price=20.0, category="clothing", title="Shirt"),
        ],
        on_date=D_NOV,
    )
    assert result["totals"]["duty"] == 3.0
    assert result["totals"]["handling"] == 2.0
    assert result["totals"]["landed_cost"] == 55.0
    assert result["regime"] == "low"


def test_high_regime_percentage_duty_and_vat(engine):
    result = engine.calculate(
        [item(unit_price=200.0, category="other", vat_included=False)],
        on_date=D_NOV,
    )
    assert result["regime"] == "high"
    # 6 % Zoll auf 200, 2 € Bearbeitung, 19 % MwSt. auf (200 + 12)
    assert result["totals"]["duty"] == 12.0
    assert result["totals"]["handling"] == 2.0
    assert result["totals"]["vat_due"] == 40.28
    assert result["totals"]["landed_cost"] == 254.28
    assert result["fee_per_category"] is None
    assert any("über 150" in warning for warning in result["warnings"])


def test_threshold_boundary(engine):
    at_limit = engine.calculate(
        [item(unit_price=150.0, category="other", vat_included=False)], on_date=D_NOV
    )
    above = engine.calculate(
        [item(unit_price=150.01, category="other", vat_included=False)], on_date=D_NOV
    )
    assert at_limit["regime"] == "low"
    assert above["regime"] == "high"


def test_low_regime_vat_not_included(engine):
    result = engine.calculate(
        [item(unit_price=100.0, category="other", vat_included=False)], on_date=D_NOV
    )
    assert result["totals"]["duty"] == 3.0
    assert result["totals"]["handling"] == 2.0
    # 19 % auf 100 + 3 € Zoll
    assert result["totals"]["vat_due"] == 19.57
    assert result["totals"]["landed_cost"] == 124.57
    assert any("Einfuhrumsatzsteuer" in warning for warning in result["warnings"])


def test_effective_dates(engine):
    aug = engine.calculate([item()], on_date=D_AUG)
    nov = engine.calculate([item()], on_date=D_NOV)
    jun = engine.calculate([item()], on_date=D_JUN)
    assert aug["totals"]["duty"] == 3.0 and aug["totals"]["handling"] == 0.0
    assert aug["totals"]["landed_cost"] == 23.0
    assert nov["totals"]["duty"] == 3.0 and nov["totals"]["handling"] == 2.0
    assert nov["totals"]["landed_cost"] == 25.0
    assert jun["totals"]["duty"] == 0.0 and jun["totals"]["handling"] == 0.0
    assert jun["regime"] == "low"


def test_coins_and_coupons_reduce_customs_base(engine):
    result = engine.calculate(
        [
            item(
                unit_price=150.0,
                category="other",
                vat_included=False,
                coins_discount=10.0,
                coupon_discount=5.0,
            )
        ],
        on_date=D_NOV,
    )
    assert result["regime"] == "low"
    assert result["totals"]["discounts"] == 15.0
    assert result["totals"]["goods"] == 135.0
    assert result["totals"]["duty"] == 3.0
    # 19 % MwSt. auf 135 + 3 € Zoll = 26,22 €
    assert result["totals"]["vat_due"] == 26.22
    assert result["totals"]["landed_cost"] == 166.22


def test_discount_clamped_to_line_value(engine):
    result = engine.calculate(
        [item(unit_price=10.0, coins_discount=20.0)], on_date=D_NOV
    )
    assert result["totals"]["discounts"] == 10.0
    assert result["totals"]["goods"] == 0.0
    assert result["totals"]["landed_cost"] == 5.0


def test_allocate_rounding_sum(engine):
    result = engine.calculate(
        [item(unit_price=10.0, title=f"Teil {i}") for i in range(3)], on_date=D_NOV
    )
    parts = [entry["duty"] for entry in result["items"]]
    assert sum(parts) == pytest.approx(3.0)
    assert sorted(parts) == [1.0, 1.0, 1.0]
    handling_parts = [entry["handling"] for entry in result["items"]]
    assert sum(handling_parts) == pytest.approx(2.0)


def test_unknown_category_warns_and_falls_back(engine):
    result = engine.calculate([item(category="raumschiff")], on_date=D_NOV)
    assert result["items"][0]["category"] == "other"
    assert any("raumschiff" in warning for warning in result["warnings"])


def test_optimizer_bundle_saving_same_category(engine):
    result = DutyOptimizer(engine).optimize(
        [item(quantity=2, unit_price=20.0)], on_date=D_NOV
    )
    op = result["optimizer"]
    assert len(op["bundle_opportunities"]) == 1
    entry = op["bundle_opportunities"][0]
    assert entry["units"] == 2
    assert entry["fee_per_category"] == 5.0
    assert entry["bundle_saving_if_combining_units"] == 5.0
    assert entry["additional_same_category_import_fees"] == 0.0
    assert any("bündeln" in s for s in op["suggestions"])
    assert "nicht unterstützt" in op["policy_note"]


def test_optimizer_marginal_fee_crosses_threshold(engine):
    result = DutyOptimizer(engine).optimize(
        [item(unit_price=140.0, category="other", vat_included=False)], on_date=D_NOV
    )
    entry = result["optimizer"]["bundle_opportunities"][0]
    assert result["regime"] == "low"
    assert entry["additional_same_category_import_fees"] > 0
    assert any("über 150" in s or "prozentualer" in s for s in result["optimizer"]["suggestions"])


def test_optimizer_no_split_recommendation(engine):
    result = DutyOptimizer(engine).optimize(
        [
            item(unit_price=20.0, category="electronics"),
            item(unit_price=20.0, category="clothing", title="Shirt"),
        ],
        on_date=D_NOV,
    )
    for suggestion in result["optimizer"]["suggestions"]:
        lower = suggestion.lower()
        if "aufteil" in lower:
            assert "nicht" in lower

from decimal import Decimal

import pytest

from pricing import CatalogSnapshot, PricingError, calculate_order
from pricing_models import (
    LineItem,
    OrderDraft,
    PromoSpec,
    SizeSpec,
    TipSpec,
    ToppingCategorySpec,
    ToppingSpec,
)


def catalog(
    *,
    sizes: dict[str, SizeSpec] | None = None,
    categories: dict[str, ToppingCategorySpec] | None = None,
    toppings: dict[str, ToppingSpec] | None = None,
    promos: dict[str, PromoSpec] | None = None,
) -> CatalogSnapshot:
    return CatalogSnapshot(
        version="test-version",
        tax_rate=Decimal("0.065"),
        sizes=sizes or {"small": SizeSpec("small", "Small", Decimal("9.99"))},
        topping_categories=categories or {
            "fractional": ToppingCategorySpec(
                "fractional", "Fractional", Decimal("0.075")
            )
        },
        toppings=toppings or {
            "mushroom": ToppingSpec("mushroom", "fractional")
        },
        promos=promos or {},
    )


def test_money_is_quantized_deterministically_without_float_drift() -> None:
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1, ("mushroom",))],
        tip=TipSpec(mode="percent", value=Decimal("10")),
    )

    breakdown = calculate_order(draft, catalog())

    assert breakdown.items_subtotal == Decimal("10.74")
    assert breakdown.discount == Decimal("0.00")
    assert breakdown.discounted_subtotal == Decimal("10.74")
    assert breakdown.tax == Decimal("0.70")
    assert breakdown.tip == Decimal("1.14")
    assert breakdown.total == Decimal("12.58")


def test_large_discount_cannot_make_subtotal_or_total_negative() -> None:
    promos = {
        "FREE": PromoSpec(
            code="FREE",
            kind="fixed_over_threshold_pre_tax",
            value=Decimal("100.00"),
            threshold=Decimal("0.00"),
        )
    }
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1)],
        promo_codes=["FREE"],
    )

    breakdown = calculate_order(draft, catalog(promos=promos))

    assert breakdown.discount == Decimal("100.00")
    assert breakdown.discounted_subtotal == Decimal("0.00")
    assert breakdown.tax == Decimal("0.00")
    assert breakdown.total == Decimal("0.00")


def test_dynamic_category_and_topping_are_priced_without_loop_changes() -> None:
    categories = {
        "seasonal": ToppingCategorySpec(
            "seasonal", "Seasonal", Decimal("0.123")
        )
    }
    toppings = {"truffle": ToppingSpec("truffle", "seasonal")}
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1, ("truffle",))]
    )

    breakdown = calculate_order(
        draft,
        catalog(categories=categories, toppings=toppings),
    )

    assert breakdown.items_subtotal == Decimal("11.22")
    assert breakdown.tax == Decimal("0.73")
    assert breakdown.total == Decimal("11.95")


@pytest.mark.parametrize(
    ("draft", "expected_message"),
    [
        (
            OrderDraft(items=[LineItem("line-1", "unknown", 1)]),
            "Unknown or inactive size",
        ),
        (
            OrderDraft(items=[LineItem("line-1", "small", 1, ("unknown",))]),
            "Unknown or inactive topping",
        ),
    ],
)
def test_unknown_or_inactive_catalog_entries_fail(
    draft: OrderDraft,
    expected_message: str,
) -> None:
    with pytest.raises(PricingError, match=expected_message):
        calculate_order(draft, catalog())


def test_unknown_topping_category_fails() -> None:
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1, ("orphan",))]
    )
    toppings = {"orphan": ToppingSpec("orphan", "missing-category")}

    with pytest.raises(PricingError, match="Unknown or inactive topping category"):
        calculate_order(draft, catalog(toppings=toppings))


def test_inactive_size_fails() -> None:
    draft = OrderDraft(items=[LineItem("line-1", "small", 1)])
    sizes = {"small": SizeSpec("small", "Small", Decimal("9.99"), is_active=False)}

    with pytest.raises(PricingError, match="Unknown or inactive size"):
        calculate_order(draft, catalog(sizes=sizes))


def test_inactive_topping_fails() -> None:
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1, ("mushroom",))]
    )
    toppings = {
        "mushroom": ToppingSpec("mushroom", "fractional", is_active=False)
    }

    with pytest.raises(PricingError, match="Unknown or inactive topping"):
        calculate_order(draft, catalog(toppings=toppings))


def test_inactive_topping_category_fails() -> None:
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1, ("mushroom",))]
    )
    categories = {
        "fractional": ToppingCategorySpec(
            "fractional", "Fractional", Decimal("0.075"), is_active=False
        )
    }

    with pytest.raises(PricingError, match="Unknown or inactive topping category"):
        calculate_order(draft, catalog(categories=categories))


def test_conflicting_promos_are_rejected_explicitly() -> None:
    promos = {
        "ILOVEPIZZA": PromoSpec(
            "ILOVEPIZZA",
            "percent_pre_tax",
            Decimal("0.10"),
            conflict_group="pre_tax_promo",
        ),
        "SAVE5": PromoSpec(
            "SAVE5",
            "fixed_over_threshold_pre_tax",
            Decimal("5.00"),
            threshold=Decimal("20.00"),
            conflict_group="pre_tax_promo",
        ),
    }
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1)],
        promo_codes=["ILOVEPIZZA", "SAVE5"],
    )

    with pytest.raises(PricingError, match="Conflicting promo codes"):
        calculate_order(draft, catalog(promos=promos))


def test_threshold_promo_does_not_apply_at_exact_boundary() -> None:
    promos = {
        "SAVE5": PromoSpec(
            "SAVE5",
            "fixed_over_threshold_pre_tax",
            Decimal("5.00"),
            threshold=Decimal("10.00"),
        )
    }
    exact_catalog = catalog(
        sizes={"small": SizeSpec("small", "Small", Decimal("10.00"))},
        promos=promos,
    )

    exact = calculate_order(
        OrderDraft(
            items=[LineItem("line-1", "small", 1)],
            promo_codes=["SAVE5"],
        ),
        exact_catalog,
    )
    above = calculate_order(
        OrderDraft(
            items=[LineItem("line-1", "small", 2)],
            promo_codes=["SAVE5"],
        ),
        exact_catalog,
    )

    assert exact.discount == Decimal("0.00")
    assert above.discount == Decimal("5.00")


def test_promo_codes_are_trimmed_and_case_normalized() -> None:
    promos = {
        "ILOVEPIZZA": PromoSpec(
            "ILOVEPIZZA",
            "percent_pre_tax",
            Decimal("0.10"),
        )
    }
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1)],
        promo_codes=[" ilovepizza "],
    )

    breakdown = calculate_order(draft, catalog(promos=promos))

    assert breakdown.discount == Decimal("1.00")


def test_empty_cart_is_rejected() -> None:
    with pytest.raises(PricingError, match="at least one line item"):
        calculate_order(OrderDraft(), catalog())


@pytest.mark.parametrize("quantity", [0, -1])
def test_non_positive_quantity_is_rejected(quantity: int) -> None:
    draft = OrderDraft(items=[LineItem("line-1", "small", quantity)])

    with pytest.raises(PricingError, match="Invalid quantity"):
        calculate_order(draft, catalog())


def test_negative_tip_is_rejected() -> None:
    draft = OrderDraft(
        items=[LineItem("line-1", "small", 1)],
        tip=TipSpec(mode="dollars", value=Decimal("-0.01")),
    )

    with pytest.raises(PricingError, match="Tip cannot be negative"):
        calculate_order(draft, catalog())

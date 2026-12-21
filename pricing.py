from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pricing_models import LineItem, OrderDraft, PriceBreakdown, quantize_cents


@dataclass(frozen=True)
class CatalogSnapshot:
    version: str
    tax_rate: Decimal
    sizes: dict
    topping_categories: dict
    toppings: dict
    promos: dict


class PricingError(ValueError):
    """Raised for invalid items, inactive catalog entries, or conflicting promos."""


def calculate_order(draft: OrderDraft, catalog: CatalogSnapshot) -> PriceBreakdown:
    if not draft.items:
        raise PricingError("Order must contain at least one line item.")

    items_subtotal = Decimal("0.00")

    for item in draft.items:
        if item.quantity <= 0:
            raise PricingError(f"Invalid quantity for line {item.line_id}: {item.quantity}")

        size = catalog.sizes.get(item.size_code)
        if size is None or not size.is_active:
            raise PricingError(f"Unknown or inactive size: {item.size_code}")

        topping_rate_sum = Decimal("0.00")
        for topping_name in item.toppings:
            topping = catalog.toppings.get(topping_name)
            if topping is None or not topping.is_active:
                raise PricingError(f"Unknown or inactive topping: {topping_name}")

            category = catalog.topping_categories.get(topping.category_code)
            if category is None or not category.is_active:
                raise PricingError(f"Unknown or inactive topping category: {topping.category_code}")

            topping_rate_sum += category.rate

        unit_price = size.base_price * (Decimal("1.00") + topping_rate_sum)
        items_subtotal += unit_price * Decimal(item.quantity)

    items_subtotal = quantize_cents(items_subtotal)

    active_codes = [c.strip().upper() for c in draft.promo_codes if c.strip()]
    applied_promos = []
    for code in active_codes:
        promo = catalog.promos.get(code)
        if promo is None or not promo.is_active:
            raise PricingError(f"Unknown or inactive promo code: {code}")
        applied_promos.append(promo)

    # Enforce explicit conflict groups instead of silently taking active_codes[0]
    seen_groups: set[str] = set()
    for promo in applied_promos:
        if promo.conflict_group:
            if promo.conflict_group in seen_groups:
                raise PricingError(f"Conflicting promo codes in group '{promo.conflict_group}'.")
            seen_groups.add(promo.conflict_group)

    discount = Decimal("0.00")
    if applied_promos:
        promo = applied_promos[0]
        if promo.kind == "percent_pre_tax":
            discount = quantize_cents(items_subtotal * promo.value)
        elif promo.kind == "fixed_over_threshold_pre_tax":
            if promo.threshold is not None and items_subtotal > promo.threshold:
                discount = quantize_cents(promo.value)
        else:
            raise PricingError(f"Unsupported promo kind: {promo.kind}")

    discounted_subtotal = max(Decimal("0.00"), items_subtotal - discount)
    tax = quantize_cents(discounted_subtotal * catalog.tax_rate)

    if draft.tip.value < Decimal("0.00"):
        raise PricingError("Tip cannot be negative.")
    if draft.tip.mode == "dollars":
        tip = quantize_cents(draft.tip.value)
    elif draft.tip.mode == "percent":
        tip = quantize_cents((discounted_subtotal + tax) * (draft.tip.value / Decimal("100")))
    else:
        raise PricingError(f"Unsupported tip mode: {draft.tip.mode}")

    total = quantize_cents(discounted_subtotal + tax + tip)
    return PriceBreakdown(
        items_subtotal=items_subtotal,
        discount=discount,
        discounted_subtotal=discounted_subtotal,
        tax=tax,
        tip=tip,
        total=total,
    )


def add_to_order(order: OrderDraft, item: LineItem) -> OrderDraft:
    """Add a line item to an order and return the updated order."""
    if item.quantity <= 0:
        raise PricingError(f"Invalid quantity for line {item.line_id}: {item.quantity}")
    if any(existing.line_id == item.line_id for existing in order.items):
        raise PricingError(f"Duplicate line id: {item.line_id}")

    order.items.append(item)
    return order


def remove_from_order(order: OrderDraft, line_id: str) -> OrderDraft:
    """Remove a line item by id and return the updated order."""
    for index, item in enumerate(order.items):
        if item.line_id == line_id:
            del order.items[index]
            return order

    raise PricingError(f"Unknown order line: {line_id}")
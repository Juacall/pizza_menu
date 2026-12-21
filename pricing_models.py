from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Literal
import uuid

CENT = Decimal("0.01")
TAX_RATE = Decimal("0.065")


def quantize_cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ToppingCategorySpec:
    code: str
    label: str
    rate: Decimal          # e.g. Decimal("0.08") for 8%
    is_active: bool = True


@dataclass(frozen=True)
class ToppingSpec:
    name: str
    category_code: str     # references ToppingCategorySpec.code
    is_active: bool = True

class OrderStatus(str, Enum):
    NOT_STARTED = "Not Started"
    STARTED = "Started"
    READY_FOR_PICKUP = "Ready for Pickup"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"


@dataclass(frozen=True)
class SizeSpec:
    code: str
    label: str
    base_price: Decimal
    is_active: bool = True


@dataclass(frozen=True)
class PromoSpec:
    code: str
    kind: Literal["percent_pre_tax", "fixed_over_threshold_pre_tax"]
    value: Decimal
    threshold: Decimal | None = None
    conflict_group: str | None = None
    is_active: bool = True


@dataclass
class LineItem:
    line_id: str
    size_code: str
    quantity: int
    toppings: tuple[str, ...] = ()


@dataclass
class TipSpec:
    mode: Literal["dollars", "percent"] = "dollars"
    value: Decimal = Decimal("0.00")


@dataclass
class OrderDraft:
    attempt_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    items: list[LineItem] = field(default_factory=list)
    promo_codes: list[str] = field(default_factory=list)
    tip: TipSpec = field(default_factory=TipSpec)


@dataclass(frozen=True)
class PriceBreakdown:
    items_subtotal: Decimal
    discount: Decimal
    discounted_subtotal: Decimal
    tax: Decimal
    tip: Decimal
    total: Decimal
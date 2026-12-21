from decimal import Decimal

from pricing_models import (
    PromoSpec,
    SizeSpec,
    ToppingCategorySpec,
    ToppingSpec,
)


SIZES: dict[str, SizeSpec] = {
    "small": SizeSpec("small", "Small pizza", Decimal("5.00")),
    "medium": SizeSpec("medium", "Medium pizza", Decimal("7.00")),
    "large": SizeSpec("large", "Large pizza", Decimal("12.00")),
}

TOPPING_CATEGORIES: dict[str, ToppingCategorySpec] = {
    "basic": ToppingCategorySpec("basic", "Basic", Decimal("0.08")),
    "premium": ToppingCategorySpec("premium", "Premium", Decimal("0.11")),
}

TOPPINGS: dict[str, ToppingSpec] = {
    "pepperoni": ToppingSpec("pepperoni", "basic"),
    "sausage": ToppingSpec("sausage", "basic"),
    "extra cheese": ToppingSpec("extra cheese", "basic"),
    "onions": ToppingSpec("onions", "basic"),
    "black olives": ToppingSpec("black olives", "basic"),
    "green peppers": ToppingSpec("green peppers", "basic"),
    "bacon": ToppingSpec("bacon", "premium"),
    "chicken": ToppingSpec("chicken", "premium"),
    "garlic": ToppingSpec("garlic", "premium"),
    "artichoke hearts": ToppingSpec("artichoke hearts", "premium"),
    "sun-dried tomatoes": ToppingSpec("sun-dried tomatoes", "premium"),
    "pineapple": ToppingSpec("pineapple", "premium"),
}

PROMOS: dict[str, PromoSpec] = {
    "ILOVEPIZZA": PromoSpec(
        code="ILOVEPIZZA",
        kind="percent_pre_tax",
        value=Decimal("0.10"),
        conflict_group="pre_tax_promo",
    ),
    "SAVE5": PromoSpec(
        code="SAVE5",
        kind="fixed_over_threshold_pre_tax",
        value=Decimal("5.00"),
        threshold=Decimal("20.00"),
        conflict_group="pre_tax_promo",
    ),
}

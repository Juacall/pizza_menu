from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from pricing import (
    CatalogSnapshot,
    PricingError,
    add_to_order,
    calculate_order,
    remove_from_order,
)
from pricing_models import LineItem, OrderDraft, TAX_RATE, TipSpec
from service_client import OrderServiceClient, OrderServiceError, ServiceOrder
from tables import PROMOS, SIZES, TOPPINGS, TOPPING_CATEGORIES


InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]


def build_catalog() -> CatalogSnapshot:
    return CatalogSnapshot(
        version="1",
        tax_rate=TAX_RATE,
        sizes=SIZES,
        topping_categories=TOPPING_CATEGORIES,
        toppings=TOPPINGS,
        promos=PROMOS,
    )


def _pause(input_fn: InputFn, output_fn: OutputFn, message: str = "Press Enter to continue.") -> None:
    output_fn(message)
    input_fn("")


def _menu_choice(
    input_fn: InputFn,
    output_fn: OutputFn,
    title: str,
    options: list[str],
) -> int:
    while True:
        output_fn(f"\n{title}")
        for index, option in enumerate(options, start=1):
            output_fn(f"{index}. {option}")
        choice = input_fn("Select an option: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            return int(choice)
        output_fn("Please select a valid menu number.")


def _money(value: Decimal) -> str:
    return f"${value:.2f}"


def _show_status_total(
    order: OrderDraft,
    catalog: CatalogSnapshot,
    output_fn: OutputFn,
    status: str,
) -> None:
    output_fn(status)
    try:
        breakdown = calculate_order(order, catalog)
        output_fn(f"Total so far: {_money(breakdown.total)}")
    except PricingError as error:
        output_fn(f"Pricing error: {error}")


def _select_size(input_fn: InputFn, output_fn: OutputFn) -> str:
    sizes = [size for size in SIZES.values() if size.is_active]
    while True:
        output_fn("\nChoose a pizza size:")
        for index, size in enumerate(sizes, start=1):
            output_fn(f"{index}. {size.label} - {_money(size.base_price)}")
        choice = input_fn("Select a size: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(sizes):
            return sizes[int(choice) - 1].code
        output_fn("Please select a valid size number.")


def _select_toppings(
    order: OrderDraft,
    item: LineItem,
    catalog: CatalogSnapshot,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> LineItem:
    toppings = [topping for topping in TOPPINGS.values() if topping.is_active]
    selected = set(item.toppings)

    output_fn("\nChoose toppings. Enter a number to add or remove it.")
    output_fn("Press Enter when you are finished.")
    for index, topping in enumerate(toppings, start=1):
        output_fn(f"{index}. {topping.name}")

    while True:
        choice = input_fn("Topping: ").strip()
        if choice == "":
            return LineItem(
                item.line_id,
                item.size_code,
                item.quantity,
                tuple(topping.name for topping in toppings if topping.name in selected),
            )
        if not choice.isdigit() or not 1 <= int(choice) <= len(toppings):
            output_fn("Please select a valid topping number or press Enter.")
            continue

        topping = toppings[int(choice) - 1]
        if topping.name in selected:
            selected.remove(topping.name)
            status = f"{topping.name} removed."
        else:
            selected.add(topping.name)
            status = f"{topping.name} added."

        preview_item = LineItem(
            item.line_id,
            item.size_code,
            item.quantity,
            tuple(topping.name for topping in toppings if topping.name in selected),
        )
        preview_order = OrderDraft(
            attempt_id=order.attempt_id,
            items=[
                preview_item if existing.line_id == item.line_id else existing
                for existing in order.items
            ],
            promo_codes=list(order.promo_codes),
            tip=order.tip,
        )
        _show_status_total(preview_order, catalog, output_fn, status)


def _replace_item(order: OrderDraft, item: LineItem) -> None:
    remove_from_order(order, item.line_id)
    add_to_order(order, item)


def _print_order(
    order: OrderDraft,
    catalog: CatalogSnapshot,
    output_fn: OutputFn,
) -> None:
    output_fn("\nCurrent order:")
    for item in order.items:
        size = catalog.sizes[item.size_code]
        toppings = ", ".join(item.toppings) if item.toppings else "no toppings"
        output_fn(f"- {size.label}: {toppings}")
    try:
        breakdown = calculate_order(order, catalog)
        subtotal_with_tip = breakdown.items_subtotal + breakdown.tip
        output_fn(f"Subtotal including tip: {_money(subtotal_with_tip)}")
        if breakdown.discount:
            output_fn(f"Discount: -{_money(breakdown.discount)}")
        output_fn(f"Tax: {_money(breakdown.tax)}")
        output_fn(f"Tip: {_money(breakdown.tip)}")
        output_fn(f"Total: {_money(breakdown.total)}")
    except PricingError as error:
        output_fn(f"Pricing error: {error}")


def _update_tip(
    order: OrderDraft,
    catalog: CatalogSnapshot,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    current_tip = order.tip.value
    if current_tip:
        output_fn(f"Current tip: {current_tip} ({order.tip.mode})")
    else:
        output_fn("Current tip: $0.00")

    choice = _menu_choice(
        input_fn,
        output_fn,
        "Tip amount",
        ["Tip in dollars", "Tip as a percentage", "Keep current tip"],
    )
    if choice == 3:
        return

    unit = "dollars" if choice == 1 else "percent"
    while True:
        value_text = input_fn(
            f"Enter tip in {unit}, or press Enter to keep the current tip: "
        ).strip()
        if value_text == "":
            return
        try:
            value = Decimal(value_text)
        except (InvalidOperation, ValueError):
            output_fn("Please enter a valid non-negative number.")
            continue
        if value < Decimal("0.00"):
            output_fn("Please enter a valid non-negative number.")
            continue

        order.tip = TipSpec(mode=unit, value=value)
        _show_status_total(order, catalog, output_fn, f"Tip updated to {value} {unit}.")
        _pause(input_fn, output_fn)
        return


def _update_order(
    order: OrderDraft,
    catalog: CatalogSnapshot,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    choice = _menu_choice(
        input_fn,
        output_fn,
        "Update order",
        [
            "Change pizza size",
            "Change toppings",
            "Add another pizza",
            "Remove a pizza",
            "Return to order",
        ],
    )
    if choice == 1:
        item = order.items[_select_item_index(order, input_fn, output_fn)]
        size_code = _select_size(input_fn, output_fn)
        item = LineItem(item.line_id, size_code, item.quantity, item.toppings)
        _replace_item(order, item)
        _show_status_total(order, catalog, output_fn, f"{SIZES[size_code].label} selected.")
        _pause(input_fn, output_fn)
    elif choice == 2:
        item = order.items[_select_item_index(order, input_fn, output_fn)]
        _replace_item(order, _select_toppings(order, item, catalog, input_fn, output_fn))
        _pause(input_fn, output_fn)
    elif choice == 3:
        _add_pizza(order, catalog, input_fn, output_fn)
    elif choice == 4:
        if len(order.items) == 1:
            output_fn("An order must contain at least one pizza.")
        else:
            index = _select_item_index(order, input_fn, output_fn)
            removed = order.items[index]
            remove_from_order(order, removed.line_id)
            output_fn("Pizza removed.")
            _show_status_total(order, catalog, output_fn, "Order updated.")
        _pause(input_fn, output_fn)


def _select_item_index(
    order: OrderDraft,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> int:
    options = []
    for item in order.items:
        size = SIZES[item.size_code]
        toppings = ", ".join(item.toppings) if item.toppings else "no toppings"
        options.append(f"{size.label} ({toppings})")
    return _menu_choice(input_fn, output_fn, "Choose a pizza", options) - 1


def _add_pizza(
    order: OrderDraft,
    catalog: CatalogSnapshot,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    size_code = _select_size(input_fn, output_fn)
    item = LineItem(str(uuid4()), size_code, 1)
    add_to_order(order, item)
    _show_status_total(order, catalog, output_fn, f"{SIZES[size_code].label} added.")
    _pause(input_fn, output_fn)


def _track_submitted_order(
    submitted: ServiceOrder,
    service_client: OrderServiceClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    output_fn(f"Order submitted. Order ID: {submitted.order_id}")
    output_fn(f"Status: {submitted.status}")
    breakdown = submitted.data.get("breakdown", {})
    if isinstance(breakdown, dict) and "total" in breakdown:
        output_fn(f"Server calculated total: {_money(Decimal(str(breakdown['total'])))}")
    _pause(input_fn, output_fn)

    while True:
        choice = _menu_choice(
            input_fn,
            output_fn,
            "Order status",
            ["Check status", "Print order description", "Advance order", "Cancel order", "Done"],
        )
        if choice == 1:
            try:
                current = service_client.get_order(submitted.order_id)
                output_fn(f"Order {current.order_id} status: {current.status}")
            except OrderServiceError as error:
                output_fn(f"Could not check order status: {error}")
            _pause(input_fn, output_fn)
        elif choice == 2:
            try:
                description = service_client.get_order_description(submitted.order_id)
                _print_order_description(description, output_fn)
            except OrderServiceError as error:
                output_fn(f"Could not get order description: {error}")
            _pause(input_fn, output_fn)
        elif choice == 3:
            try:
                advanced = service_client.advance_order(submitted.order_id)
                output_fn(f"Order {advanced.order_id} status: {advanced.status}")
            except OrderServiceError as error:
                output_fn(f"Could not advance order: {error}")
            _pause(input_fn, output_fn)
        elif choice == 4:
            try:
                cancelled = service_client.cancel_order(submitted.order_id)
                output_fn(f"Order {cancelled.order_id} status: {cancelled.status}")
            except OrderServiceError as error:
                output_fn(f"Could not cancel order: {error}")
            _pause(input_fn, output_fn)
            return
        else:
            return


def _print_order_description(
    description: dict,
    output_fn: OutputFn,
) -> None:
    output_fn(f"\nOrder description: {description['order_id']}")
    output_fn(f"Status: {description['status']}")
    for item in description.get("items", []):
        toppings = ", ".join(item.get("toppings", [])) or "no toppings"
        output_fn(
            f"- {item['quantity']} x {item['size_code']} pizza ({toppings})"
        )
    promo_codes = description.get("promo_codes", [])
    if promo_codes:
        output_fn(f"Promos: {', '.join(promo_codes)}")
    tip = description.get("tip", {})
    output_fn(f"Tip: {tip.get('value', '0.00')} ({tip.get('mode', 'dollars')})")
    breakdown = description.get("breakdown", {})
    if "total" in breakdown:
        output_fn(f"Total: ${breakdown['total']}")


def _check_existing_order(
    service_client: OrderServiceClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    order_id = input_fn("Enter order ID, or press Enter to go back: ").strip()
    if not order_id:
        return
    try:
        order = service_client.get_order(order_id)
    except OrderServiceError as error:
        output_fn(f"Could not check order status: {error}")
        _pause(input_fn, output_fn)
        return
    _track_submitted_order(order, service_client, input_fn, output_fn)


def _review_order(
    order: OrderDraft,
    catalog: CatalogSnapshot,
    service_client: OrderServiceClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> str:
    while True:
        _print_order(order, catalog, output_fn)
        if order.promo_codes:
            output_fn(f"Promo code: {order.promo_codes[-1]}")
        choice = _menu_choice(
            input_fn,
            output_fn,
            "Order actions",
            ["Update order", "Cancel order", "Add promo code", "Add/update tip", "Finish order"],
        )
        if choice == 1:
            _update_order(order, catalog, input_fn, output_fn)
        elif choice == 2:
            output_fn("Order canceled.")
            _pause(input_fn, output_fn)
            return "cancelled"
        elif choice == 3:
            code = input_fn("Enter promo code: ").strip().upper()
            if not code:
                output_fn("Promo code cannot be empty.")
            elif code not in catalog.promos:
                output_fn(f"Unknown or inactive promo code: {code}")
            elif order.promo_codes and order.promo_codes[0] != code:
                output_fn("Cannot be used with existing promo codes..")
            else:
                order.promo_codes = [code]
                output_fn(f"Promo code {code} added.")
            _pause(input_fn, output_fn)
        elif choice == 4:
            _update_tip(order, catalog, input_fn, output_fn)
        else:
            output_fn("Submitting order...")
            try:
                submitted = service_client.submit_order(order)
            except OrderServiceError as error:
                output_fn(f"Could not submit order: {error}")
                _pause(input_fn, output_fn)
                continue
            _track_submitted_order(submitted, service_client, input_fn, output_fn)
            return "finished"


def _start_order(
    service_client: OrderServiceClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    catalog = build_catalog()
    order = OrderDraft()
    _add_pizza(order, catalog, input_fn, output_fn)

    while True:
        _print_order(order, catalog, output_fn)
        choice = _menu_choice(
            input_fn,
            output_fn,
            "Next step",
            ["Add toppings", "Finalize order", "Change pizza size", "Add another pizza"],
        )
        if choice == 1:
            item = order.items[_select_item_index(order, input_fn, output_fn)]
            _replace_item(order, _select_toppings(order, item, catalog, input_fn, output_fn))
            _pause(input_fn, output_fn)
        elif choice == 2:
            result = _review_order(order, catalog, service_client, input_fn, output_fn)
            if result in {"finished", "cancelled"}:
                return
        elif choice == 3:
            item = order.items[_select_item_index(order, input_fn, output_fn)]
            size_code = _select_size(input_fn, output_fn)
            _replace_item(
                order,
                LineItem(item.line_id, size_code, item.quantity, item.toppings),
            )
            _show_status_total(order, catalog, output_fn, f"{SIZES[size_code].label} selected.")
            _pause(input_fn, output_fn)
        else:
            _add_pizza(order, catalog, input_fn, output_fn)


def run_cli(
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
    service_client: OrderServiceClient | None = None,
) -> None:
    if service_client is None:
        service_client = OrderServiceClient()
    while True:
        choice = _menu_choice(
            input_fn,
            output_fn,
            "Pizza Order",
            ["Start order", "Cancel order", "Check order status", "Exit"],
        )
        if choice == 1:
            _start_order(service_client, input_fn, output_fn)
        elif choice == 2:
            output_fn("Order canceled.")
            _pause(input_fn, output_fn)
        elif choice == 3:
            _check_existing_order(service_client, input_fn, output_fn)
        else:
            output_fn("Goodbye.")
            return


if __name__ == "__main__":
    run_cli()
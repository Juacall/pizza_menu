from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from pricing import CatalogSnapshot
from pricing_models import SizeSpec, ToppingCategorySpec, ToppingSpec
from service.app import CreateOrderIn, LineItemIn, OrderStore, TipIn, app


def snapshot() -> CatalogSnapshot:
    return CatalogSnapshot(
        version="catalog-v1",
        tax_rate=Decimal("0.065"),
        sizes={"small": SizeSpec("small", "Small", Decimal("5.00"))},
        topping_categories={
            "basic": ToppingCategorySpec("basic", "Basic", Decimal("0.08"))
        },
        toppings={"pepperoni": ToppingSpec("pepperoni", "basic")},
        promos={},
    )


def create_payload() -> CreateOrderIn:
    return CreateOrderIn(
        items=[LineItemIn(size_code="small", quantity=1, toppings=["pepperoni"])],
        tip=TipIn(mode="dollars", value="1.25"),
    )


def test_committed_order_keeps_breakdown_and_catalog_version_after_catalog_changes() -> None:
    state = {"version": "catalog-v1", "rate": Decimal("0.08"), "active": True}

    def build_live_catalog() -> CatalogSnapshot:
        return CatalogSnapshot(
            version=state["version"],
            tax_rate=Decimal("0.065"),
            sizes={"small": SizeSpec("small", "Small", Decimal("5.00"))},
            topping_categories={
                "basic": ToppingCategorySpec(
                    "basic", "Basic", state["rate"], is_active=state["active"]
                )
            },
            toppings={
                "pepperoni": ToppingSpec(
                    "pepperoni", "basic", is_active=state["active"]
                )
            },
            promos={},
        )

    store = OrderStore(build_live_catalog)

    _, record = store.create_order("attempt-1", create_payload())
    original_breakdown = record["breakdown"].copy()

    state["version"] = "catalog-v2"
    state["rate"] = Decimal("0.99")
    state["active"] = False

    stored = store.get_order(record["order_id"])
    assert stored["catalog_version"] == "catalog-v1"
    assert stored["breakdown"] == original_breakdown


@pytest.mark.parametrize(
    "payload",
    [
        {"items": [{"size_code": "unknown", "quantity": 1}]},
        {"items": [{"size_code": "small", "quantity": 1, "toppings": ["unknown"]}]},
    ],
)
def test_service_rejects_invalid_catalog_entries_with_422(payload: dict) -> None:
    from service.app import configure_store

    configure_store(snapshot)
    client = TestClient(app)
    response = client.post(
        "/orders",
        json=payload,
        headers={"Idempotency-Key": "invalid-entry-test"},
    )

    assert response.status_code == 422


def test_service_returns_order_description() -> None:
    from service.app import configure_store

    configure_store(snapshot)
    client = TestClient(app)
    created = client.post(
        "/orders",
        json=create_payload().model_dump(),
        headers={"Idempotency-Key": "description-test"},
    )
    order_id = created.json()["order_id"]

    response = client.get(f"/orders/{order_id}/description")

    assert response.status_code == 200
    description = response.json()
    assert description["order_id"] == order_id
    assert description["items"][0]["size_code"] == "small"
    assert description["tip"] == {"mode": "dollars", "value": "1.25"}

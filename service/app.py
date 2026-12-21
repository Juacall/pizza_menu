from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal
import hashlib
import json
import threading
import uuid
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from pricing import CatalogSnapshot, PricingError, calculate_order
from pricing_models import LineItem, OrderDraft, OrderStatus, PriceBreakdown, TAX_RATE, TipSpec
from tables import PROMOS, SIZES, TOPPINGS, TOPPING_CATEGORIES

app = FastAPI(title="Pizza Order Service")


class LineItemIn(BaseModel):
    size_code: str
    quantity: int = Field(gt=0)
    toppings: list[str] = Field(default_factory=list)


class TipIn(BaseModel):
    mode: Literal["dollars", "percent"] = "dollars"
    value: str = "0.00"


class CreateOrderIn(BaseModel):
    items: list[LineItemIn] = Field(min_length=1)
    promo_codes: list[str] = Field(default_factory=list)
    tip: TipIn = Field(default_factory=TipIn)


NEXT_STATUS: dict[OrderStatus, OrderStatus] = {
    OrderStatus.NOT_STARTED: OrderStatus.STARTED,
    OrderStatus.STARTED: OrderStatus.READY_FOR_PICKUP,
    OrderStatus.READY_FOR_PICKUP: OrderStatus.DELIVERED,
}


class OrderStore:
    def __init__(self, catalog_builder) -> None:
        self._lock = threading.Lock()
        self._catalog_builder = catalog_builder
        self._orders: dict[str, dict] = {}
        self._idempotency: dict[str, dict] = {}

    @staticmethod
    def _payload_hash(payload: CreateOrderIn) -> str:
        canonical = json.dumps(payload.model_dump(), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get_idempotency(self, key: str) -> dict | None:
        with self._lock:
            return self._idempotency.get(key)

    def create_order(self, key: str, payload: CreateOrderIn) -> tuple[int, dict]:
        payload_hash = self._payload_hash(payload)

        with self._lock:
            existing = self._idempotency.get(key)
            if existing is not None:
                if existing["payload_hash"] != payload_hash:
                    raise HTTPException(
                        status_code=409,
                        detail="Idempotency-Key already used with a different payload.",
                    )
                if existing["state"] == "IN_PROGRESS":
                    return 202, {"state": "IN_PROGRESS", "idempotency_key": key}
                return 200, existing["response"]

            self._idempotency[key] = {
                "state": "IN_PROGRESS",
                "payload_hash": payload_hash,
                "response": None,
            }

        try:
            snapshot: CatalogSnapshot = self._catalog_builder()
            draft = OrderDraft(
                attempt_id=key,
                items=[
                    LineItem(
                        line_id=str(uuid.uuid4())[:8],
                        size_code=i.size_code.strip().lower(),
                        quantity=i.quantity,
                        toppings=tuple(t.strip().lower() for t in i.toppings),
                    )
                    for i in payload.items
                ],
                promo_codes=payload.promo_codes,
                tip=TipSpec(mode=payload.tip.mode, value=Decimal(payload.tip.value)),
            )
            breakdown: PriceBreakdown = calculate_order(draft, snapshot)
            order_id = str(uuid.uuid4())[:8]
            record = {
                "order_id": order_id,
                "catalog_version": snapshot.version,
                "status": OrderStatus.NOT_STARTED.value,
                "breakdown": {k: str(v) for k, v in asdict(breakdown).items()},
                "items": [i.model_dump() for i in payload.items],
                "promo_codes": payload.promo_codes,
                "tip": payload.tip.model_dump(),
            }
        except (PricingError, ArithmeticError, ValueError) as exc:
            with self._lock:
                self._idempotency.pop(key, None)
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        with self._lock:
            self._orders[order_id] = record
            self._idempotency[key] = {
                "state": "COMPLETED",
                "payload_hash": payload_hash,
                "order_id": order_id,
                "response": record,
            }
        return 201, record

    def get_order(self, order_id: str) -> dict:
        with self._lock:
            order = self._orders.get(order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        return order

    def describe_order(self, order_id: str) -> dict:
        order = self.get_order(order_id)
        return {
            "order_id": order["order_id"],
            "status": order["status"],
            "items": order["items"],
            "promo_codes": order["promo_codes"],
            "tip": order["tip"],
            "breakdown": order["breakdown"],
        }

    def cancel_order(self, order_id: str) -> dict:
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found.")
            if order["status"] != OrderStatus.NOT_STARTED.value:
                raise HTTPException(
                    status_code=409,
                    detail={"error": "Order cannot be cancelled.", "status": order["status"]},
                )
            order["status"] = OrderStatus.CANCELLED.value
            return order

    def advance_order(self, order_id: str) -> dict:
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found.")
            current = OrderStatus(order["status"])
            nxt = NEXT_STATUS.get(current)
            if nxt is None:
                raise HTTPException(
                    status_code=409,
                    detail={"error": "Order is terminal.", "status": order["status"]},
                )
            order["status"] = nxt.value
            return order


# Wire your build_catalog_snapshot() function from your seeded tables
STORE: OrderStore | None = None


def configure_store(catalog_builder) -> None:
    global STORE
    STORE = OrderStore(catalog_builder)


def build_catalog() -> CatalogSnapshot:
    return CatalogSnapshot(
        version="1",
        tax_rate=TAX_RATE,
        sizes=SIZES,
        topping_categories=TOPPING_CATEGORIES,
        toppings=TOPPINGS,
        promos=PROMOS,
    )


configure_store(build_catalog)


@app.post("/orders", status_code=201)
def post_order(
    payload: CreateOrderIn,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
):
    assert STORE is not None, "Store not configured"
    code, body = STORE.create_order(idempotency_key, payload)
    return body if code == 201 else body  # Set Response status_code in real handler if needed


@app.get("/idempotency/{key}")
def check_idempotency(key: str):
    assert STORE is not None, "Store not configured"
    entry = STORE.get_idempotency(key)
    if entry is None:
        raise HTTPException(status_code=404, detail="Idempotency key not found.")
    return {
        "key": key,
        "state": entry["state"],
        "order_id": entry.get("order_id"),
        "order": entry.get("response"),
    }


@app.get("/orders/{order_id}")
def get_order(order_id: str):
    assert STORE is not None, "Store not configured"
    return STORE.get_order(order_id)


@app.get("/orders/{order_id}/description")
def describe_order(order_id: str):
    assert STORE is not None, "Store not configured"
    return STORE.describe_order(order_id)


@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str):
    assert STORE is not None, "Store not configured"
    return STORE.cancel_order(order_id)


@app.post("/orders/{order_id}/advance")
def advance_order(order_id: str):
    assert STORE is not None, "Store not configured"
    return STORE.advance_order(order_id)
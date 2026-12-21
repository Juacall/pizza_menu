from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pricing_models import OrderDraft


class OrderServiceError(RuntimeError):
    """Raised when the order service cannot accept or retrieve an order."""


class OrderServiceConnectionError(OrderServiceError):
    """Raised when the order service cannot be reached."""


@dataclass(frozen=True)
class ServiceOrder:
    order_id: str
    status: str
    data: dict[str, Any]


class OrderServiceClient:
    def __init__(self, base_url: str | None = None, timeout: float = 5.0) -> None:
        self.base_url = (base_url or os.getenv("PIZZA_SERVICE_URL", "http://127.0.0.1:8000")).rstrip("/")
        self.timeout = timeout

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request_headers = {"Accept": "application/json"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)

        request = Request(
            f"{self.base_url}{path}",
            data=body,
            headers=request_headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                response_body = response.read().decode("utf-8")
        except HTTPError as error:
            try:
                detail = json.loads(error.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                detail = error.reason
            raise OrderServiceError(f"Service request failed ({error.code}): {detail}") from error
        except (URLError, TimeoutError, OSError) as error:
            raise OrderServiceConnectionError(f"Could not reach order service: {error}") from error

        try:
            return json.loads(response_body)
        except json.JSONDecodeError as error:
            raise OrderServiceError("Order service returned invalid JSON.") from error

    @staticmethod
    def _to_service_order(data: dict[str, Any]) -> ServiceOrder:
        order_id = data.get("order_id")
        status = data.get("status")
        if not isinstance(order_id, str) or not isinstance(status, str):
            raise OrderServiceError("Order service returned an invalid order response.")
        return ServiceOrder(order_id, status, data)

    def submit_order(self, order: OrderDraft) -> ServiceOrder:
        payload = {
            "items": [
                {
                    "size_code": item.size_code,
                    "quantity": item.quantity,
                    "toppings": list(item.toppings),
                }
                for item in order.items
            ],
            "promo_codes": list(order.promo_codes),
            "tip": {
                "mode": order.tip.mode,
                "value": str(order.tip.value),
            },
        }
        try:
            response = self._request(
                "POST",
                "/orders",
                payload,
                {"Idempotency-Key": order.attempt_id},
            )
            return self._to_service_order(response)
        except OrderServiceConnectionError as original_error:
            try:
                idempotency = self.check_idempotency(order.attempt_id)
            except OrderServiceError:
                raise original_error
            if idempotency.get("state") == "COMPLETED" and idempotency.get("order"):
                return self._to_service_order(idempotency["order"])
            raise OrderServiceConnectionError(
                "Order submission is still in progress. Keep the idempotency key and check again."
            ) from original_error

    def check_idempotency(self, key: str) -> dict[str, Any]:
        return self._request("GET", f"/idempotency/{key}")

    def get_order(self, order_id: str) -> ServiceOrder:
        return self._to_service_order(self._request("GET", f"/orders/{order_id}"))

    def get_order_description(self, order_id: str) -> dict[str, Any]:
        return self._request("GET", f"/orders/{order_id}/description")

    def cancel_order(self, order_id: str) -> ServiceOrder:
        return self._to_service_order(self._request("POST", f"/orders/{order_id}/cancel"))

    def advance_order(self, order_id: str) -> ServiceOrder:
        return self._to_service_order(self._request("POST", f"/orders/{order_id}/advance"))

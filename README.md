## Design

How do you represent money and calculate the order total? Where is pricing
logic located, and does it run in the order builder, the order service, or both?
Why?

I will represent money as a Decimal. Doubles and Floats do not have exact decimal matches which can create unexpected totals..
The pricing logic will exist outside as an import to be shared by both modules. This is so the service and builder can calculate the price with the customers choice.


How does your design handle adding a new size, topping category, or promo
code, including a promo that has its own conditions and conflicts with other
promos?

I will use tables  pizza_sizes, topping_categories, toppings, and promotions to keep track of the catalog entities. Allowing flexibility and not requiring code changes to update each. I will use active flags to enable or disable specific items. We can use conditions and conflicts tables to validate promo codes. For this exercise. We will avoid the specific tables for conflicts and conditions.

How does your order lifecycle work? Walk through a customer retrying a
submission after a timeout, and a customer trying to cancel at the moment

Not Started → Started → Ready for Pickup → Delivered
Not Started → Canceled
Update or Cancel can only happen when status == Not Started.

On a submission timeout, the client checks the order service for the attempt's Idempotency-Key before asking the customer to act. If the server already recorded a completed order for that key, the client updates the view to that order_id and status without re-submitting; if the key is still IN_PROGRESS, it surfaces a pending state rather than racing. Only when the key is absent does it require an explicit customer resubmit 

What did you deliberately cut or fake to stay in the timebox, and what would
you build next?

The retry and network timeout tests and flow. I built with the assumption it could happen but have not tested.

## Run locally without Docker

Install the dependencies:

```powershell
python -m pip install -r requirements.txt
```

Start the order service in terminal 1:

```powershell
uvicorn service.app:app --reload
```

Start the interactive order builder in terminal 2:

```powershell
python cli.py
```

The CLI uses `http://127.0.0.1:8000` by default. Set `PIZZA_SERVICE_URL` if the
service uses another host or port.

On Windows PowerShell, use:

```powershell
$env:PIZZA_SERVICE_URL = "http://127.0.0.1:8000"
python cli.py
```

## Run tests

```powershell
pytest -q
```

The suite covers Decimal pricing, catalog validation and isolation, promo
rules, draft validation, service responses, idempotency, and order cancellation.

## Run with Docker

Start the order service:

```powershell
docker compose up --build api
```

In another terminal, run the interactive CLI:

```powershell
docker compose --profile cli run --rm cli
```

The CLI connects to the service at `http://api:8000` inside the Compose network.
Stop the service with `docker compose down`.

## Order service API

The service runs at `http://127.0.0.1:8000` locally.

Create an order. The `Idempotency-Key` must be reused if the client retries:

```powershell
curl.exe -X POST http://127.0.0.1:8000/orders `
  -H "Content-Type: application/json" `
  -H "Idempotency-Key: attempt-123" `
  -d "{\"items\":[{\"size_code\":\"medium\",\"quantity\":1,\"toppings\":[\"pepperoni\"]}],\"promo_codes\":[],\"tip\":{\"mode\":\"percent\",\"value\":\"10\"}}"
```

Check whether an idempotency-key was completed:

```powershell
curl.exe http://127.0.0.1:8000/idempotency/attempt-123
```

Get an order and its current status:

```powershell
curl.exe http://127.0.0.1:8000/orders/ORDER_ID
```

Get an order description:

```powershell
curl.exe http://127.0.0.1:8000/orders/ORDER_ID/description
```

Cancel an order while its status is `Not Started`:

```powershell
curl.exe -X POST http://127.0.0.1:8000/orders/ORDER_ID/cancel
```

Advance an order through its lifecycle:

```powershell
curl.exe -X POST http://127.0.0.1:8000/orders/ORDER_ID/advance
```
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
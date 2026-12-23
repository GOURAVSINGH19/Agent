"""Return planner (build step 4).

To build, in this order:
1. Load the order with `owned_order`, so a customer can only act on their own orders.
2. Decide with `check_return` and `refund_needs_manager` from app.policy.rules,
   using the policy of the user's store.
3. Save a ReturnRequest. Its unique item and idempotency_key make retries safe.
4. Under the store's limit: create the RMA, then refund. Otherwise create an Approval
   and stop.
"""

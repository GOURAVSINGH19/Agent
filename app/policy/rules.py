"""The rules that decide money and returns.

They live in code so that no message or prompt can change them. The model may explain
these results to a customer, but it never makes the decision. Each store sets its own
limits, which are passed in as a StorePolicy.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class StorePolicy:
    return_window_days: int = 30
    auto_refund_limit_cents: int = 50_00
    no_exchange_once_opened: frozenset[str] = frozenset({"food"})


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


def check_return(
    policy: StorePolicy, *, purchased_at: datetime, now: datetime, good_condition: bool
) -> Decision:
    days = policy.return_window_days
    if now - purchased_at >= timedelta(days=days):
        return Decision(False, f"The item was bought {days} or more days ago.")
    if not good_condition:
        return Decision(False, "The item is not in good condition.")
    return Decision(True, "The item is inside the return window and in good condition.")


def check_exchange(
    policy: StorePolicy, *, category: str, opened: bool, good_condition: bool
) -> Decision:
    if not good_condition:
        return Decision(False, "The item is not in good condition.")
    if opened and category in policy.no_exchange_once_opened:
        return Decision(False, f"Opened {category} cannot be exchanged.")
    return Decision(True, "The item can be exchanged.")


def refund_needs_manager(policy: StorePolicy, refund_cents: int) -> bool:
    if refund_cents <= 0:
        raise ValueError("A refund must be more than zero")
    return refund_cents >= policy.auto_refund_limit_cents

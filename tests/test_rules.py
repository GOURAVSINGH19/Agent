from datetime import UTC, datetime, timedelta

import pytest

from app.policy.rules import StorePolicy, check_exchange, check_return, refund_needs_manager

DEFAULT = StorePolicy()
STRICT = StorePolicy(
    return_window_days=14,
    auto_refund_limit_cents=20_00,
    no_exchange_once_opened=frozenset({"cosmetics"}),
)
NOW = datetime(2026, 1, 31, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("age", "good_condition", "allowed"),
    [
        (timedelta(days=5), True, True),
        (timedelta(days=30) - timedelta(seconds=1), True, True),
        (timedelta(days=30), True, False),
        (timedelta(days=45), True, False),
        (timedelta(days=5), False, False),
    ],
)
def test_return_window_and_condition(age, good_condition, allowed):
    decision = check_return(DEFAULT, purchased_at=NOW - age, now=NOW, good_condition=good_condition)
    assert decision.allowed is allowed


@pytest.mark.parametrize(("cents", "needed"), [(1, False), (4999, False), (5000, True)])
def test_refunds_of_50_dollars_or_more_need_a_manager(cents, needed):
    assert refund_needs_manager(DEFAULT, cents) is needed


@pytest.mark.parametrize("cents", [0, -100])
def test_refund_must_be_positive(cents):
    with pytest.raises(ValueError):
        refund_needs_manager(DEFAULT, cents)


@pytest.mark.parametrize(
    ("category", "opened", "good_condition", "allowed"),
    [
        ("apparel", True, True, True),
        ("food", False, True, True),
        ("food", True, True, False),
        ("apparel", False, False, False),
    ],
)
def test_exchange(category, opened, good_condition, allowed):
    decision = check_exchange(
        DEFAULT, category=category, opened=opened, good_condition=good_condition
    )
    assert decision.allowed is allowed


def test_each_store_uses_its_own_limits():
    bought = NOW - timedelta(days=14)
    assert check_return(DEFAULT, purchased_at=bought, now=NOW, good_condition=True).allowed
    declined = check_return(STRICT, purchased_at=bought, now=NOW, good_condition=True)
    assert not declined.allowed and "14 or more days" in declined.reason

    assert not refund_needs_manager(DEFAULT, 20_00)
    assert refund_needs_manager(STRICT, 20_00)

    assert check_exchange(STRICT, category="food", opened=True, good_condition=True).allowed
    assert not check_exchange(
        STRICT, category="cosmetics", opened=True, good_condition=True
    ).allowed

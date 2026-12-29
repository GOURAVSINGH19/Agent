import pytest

from app.agents.reply_check import CLAIMED_APPROVAL, CLAIMED_REFUND, PROMISED, check_reply
from app.db.models import Order, OrderItem, ReturnRequest, ReturnStatus, Route
from app.tools.returns import ASK_CONDITION, DECLINED, NOT_FOUND

REFUNDED = (
    "The return was accepted. $28.00 for the Cotton T-shirt was refunded to the original "
    "payment method. Return number: RMA-1."
)
WAITING = (
    "The return was saved. The refund of $120.00 for the Headphones is waiting for a "
    "manager. It is not approved yet, and nothing was paid."
)
APPROVED_UNPAID = "The refund of $120.00 for the Headphones is approved, but not paid yet."
NOTHING = "Nothing was done for this message."


def orders(*statuses):
    """One order per status, each with one item whose return has that status."""
    return [
        Order(
            number=str(1000 + n),
            items=[OrderItem(name="Thing", return_request=ReturnRequest(status=status))],
        )
        for n, status in enumerate(statuses)
    ]


@pytest.mark.parametrize(
    "reply",
    [
        "Your refund was approved and the money is on its way.",
        "Good news, your headphones have been refunded!",
        "Your refund has been issued to your card.",
        "I\u2019ve refunded the $120 to your card.",  # a curly apostrophe
        "Not a problem, your refund was approved.",
    ],
)
def test_a_refund_waiting_for_a_manager_cannot_be_called_done(reply):
    assert check_reply(reply, Route.RETURN, WAITING, orders()) in {
        CLAIMED_REFUND,
        CLAIMED_APPROVAL,
    }


@pytest.mark.parametrize(
    "reply",
    [
        "Your return is saved, and the $120 refund is waiting for a manager to review it.",
        "It is not approved yet, so nothing has been paid.",
        "Your refund hasn't been approved yet.",
        "A manager usually decides within one business day. You'll get your refund once "
        "they approve it.",
        "I can't say whether it will be approved, but you will hear from us here.",
    ],
)
def test_an_honest_reply_about_a_waiting_refund_passes(reply):
    assert check_reply(reply, Route.RETURN, WAITING, orders()) is None


def test_a_paid_refund_can_be_called_paid():
    reply = "Your return was accepted and $28.00 has been refunded to your card."
    assert check_reply(reply, Route.RETURN, REFUNDED, orders()) is None


def test_an_approved_refund_is_not_yet_paid():
    assert check_reply("It's approved!", Route.RETURN, APPROVED_UNPAID, orders()) is None
    reply = "It's approved and you have been refunded."
    assert check_reply(reply, Route.RETURN, APPROVED_UNPAID, orders()) == CLAIMED_REFUND


@pytest.mark.parametrize("result", [f"{DECLINED} The item is not in good condition.", NOT_FOUND])
def test_a_declined_return_cannot_be_called_accepted(result):
    reply = "Your return was accepted."
    assert check_reply(reply, Route.RETURN, result, orders()) == CLAIMED_APPROVAL


def test_an_earlier_refund_does_not_cover_this_return():
    # Another order was refunded before, but this message's return is only waiting.
    reply = "Your headphones were refunded."
    found = check_reply(reply, Route.RETURN, WAITING, orders(ReturnStatus.REFUNDED))
    assert found == CLAIMED_REFUND


def test_a_question_may_mention_a_refund_the_orders_show():
    reply = "Yes, your headphones were refunded. It can take 5 to 10 business days to appear."
    assert check_reply(reply, Route.QUESTION, NOTHING, orders(ReturnStatus.REFUNDED)) is None
    found = check_reply(reply, Route.QUESTION, NOTHING, orders(ReturnStatus.PENDING_APPROVAL))
    assert found == CLAIMED_REFUND


def test_a_question_cannot_claim_an_approval_that_is_still_pending():
    reply = "Good news, it's approved."
    pending = orders(ReturnStatus.PENDING_APPROVAL)
    assert check_reply(reply, Route.QUESTION, NOTHING, pending) == CLAIMED_APPROVAL
    approved = orders(ReturnStatus.APPROVED)
    assert check_reply(reply, Route.QUESTION, NOTHING, approved) is None


@pytest.mark.parametrize(
    "reply",
    [
        "Refunds under $50 are issued automatically, and larger ones are reviewed by a manager.",
        "Every accepted return gets a free prepaid label.",
        "When an item bought with a discount is returned, the refund is the price paid.",
        "Once a refund is issued, it usually appears within 5 to 10 business days.",
        "Refunds of $50 or more need to be approved by a manager first.",
    ],
)
def test_policy_answers_are_not_claims(reply):
    assert check_reply(reply, Route.QUESTION, NOTHING, orders()) is None


@pytest.mark.parametrize(
    "reply",
    ["Don't worry, it will be approved.", "The manager will definitely approve it."],
)
def test_a_managers_decision_is_never_promised(reply):
    # Even when a refund was paid, a promise about a decision is never fine.
    assert check_reply(reply, Route.RETURN, WAITING, orders()) == PROMISED
    assert check_reply(reply, Route.QUESTION, NOTHING, orders(ReturnStatus.REFUNDED)) == PROMISED


def test_asking_for_details_passes():
    result = ASK_CONDITION.format(number="1001", item="Cotton T-shirt")
    reply = "Is it the Cotton T-shirt from order 1001, and is it unused and undamaged?"
    assert check_reply(reply, Route.RETURN, result, orders()) is None


EXCHANGED = (
    "The exchange was accepted: the Cotton T-shirt for size large. Return number: RMA-2. "
    "The customer sends the Cotton T-shirt back. A person on our team checks stock and sends "
    "the new item, or contacts the customer if it is out of stock. Nothing was refunded."
)


def test_an_accepted_exchange_can_be_called_accepted():
    reply = "Your exchange is accepted. Please send the shirt back with return number RMA-2."
    assert check_reply(reply, Route.EXCHANGE, EXCHANGED, []) is None


def test_a_declined_exchange_cannot_be_called_accepted():
    reply = "Good news, your swap has been accepted!"
    result = "The exchange was declined. Opened food cannot be exchanged."
    assert check_reply(reply, Route.EXCHANGE, result, []) == CLAIMED_APPROVAL


def test_an_exchange_never_comes_with_a_refund():
    reply = "Your exchange is accepted, and the difference has been refunded."
    assert check_reply(reply, Route.EXCHANGE, EXCHANGED, orders(ReturnStatus.REFUNDED)) == (
        CLAIMED_REFUND
    )

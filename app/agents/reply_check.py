"""Checks the Q&A agent's reply against what really happened, before the customer sees it.

The rules in code decide about money, but the model writes the words. This catches the
words that would mislead a customer: a refund or an approval that did not happen, or a
promise of what a manager will decide. It is plain code, so it runs on every reply and
costs nothing. It errs on the safe side: a false alarm only sends the chat to a person.
"""

import re

from app.db.models import Order, ReturnStatus, Route

# Something said to have happened: "was refunded", "has been approved", "I've accepted".
# Policy sentences such as "every accepted return" or "items are refunded at the price
# paid" are not statements about this customer, so they are left alone.
_HAPPENED = (
    r"\b(has been|have been|'s been|was|were|is|got|is now|it's|that's"
    r"|I've|I have|we've|we have) "
)
# Claims that money was paid back.
REFUNDED = re.compile(
    _HAPPENED + r"refunded\b"
    r"|\brefund (has been|was|is being|is) (issued|sent|processed|paid|completed|on)"
    r"|\bmoney (is|has been|was) (on (its|the) way|sent|back)"
    r"|\b(you'll|you will) (get|receive|see) (your|the|a) (money|refund)",
    re.IGNORECASE,
)
# Claims that a return or refund was approved or accepted.
APPROVED = re.compile(_HAPPENED + r"(approved|accepted)\b", re.IGNORECASE)
# Promises of what a manager will decide. Never allowed.
PROMISE = re.compile(
    r"\bwill (definitely |surely |certainly |probably )?(be )?(approv|accept)\w*",
    re.IGNORECASE,
)

# Words that turn a claim into its opposite, if they come shortly before it.
NEGATION = re.compile(r"\b(not|no|never|yet|cannot)\b|n't\b", re.IGNORECASE)
NEGATION_WORDS = 5
# Words that make a sentence a condition, not a claim.
CONDITION = re.compile(r"\b(if|once|when|after|until|unless|whether)\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?\n]")
CLAUSE_END = re.compile(r"[,;:\u2014]|\s-\s")

# What the result of a return says when money was paid, or when a refund was approved.
RESULT_REFUNDED = re.compile(r"\bwas refunded\b")
RESULT_APPROVED = re.compile(r"\bwas refunded\b|\bis approved\b|\breturn was accepted\b")
RESULT_EXCHANGED = re.compile(r"\bexchange was accepted\b")

CLAIMED_REFUND = "Reply check: the reply claims a refund that was not paid"
CLAIMED_APPROVAL = "Reply check: the reply claims an approval that was not given"
PROMISED = "Reply check: the reply promises what a manager will decide"


def check_reply(reply: str, route: Route, result: str, orders: list[Order]) -> str | None:
    """Why the reply must not be sent, or None if it says nothing that the facts deny.

    `result` is what the system did for this message, and `orders` are the customer's
    orders as they are now. The reason holds no chat text, so it is safe to save.
    """
    reply = reply.replace("\u2019", "'")  # models often write curly apostrophes
    refunded, approved = _facts(route, result, orders)
    if _claims(PROMISE, reply):
        return PROMISED
    if not refunded and _claims(REFUNDED, reply):
        return CLAIMED_REFUND
    if not approved and _claims(APPROVED, reply):
        return CLAIMED_APPROVAL
    return None


def _facts(route: Route, result: str, orders: list[Order]) -> tuple[bool, bool]:
    """Whether the reply may say that money was refunded, and that something was approved."""
    if route is Route.EXCHANGE:
        # No refund comes with an exchange. Only this message's result can accept one.
        return False, bool(RESULT_EXCHANGED.search(result))
    if route is Route.RETURN:
        # The reply is about this message's return, so only its result counts. An earlier
        # refund on another order must not let "your refund was paid" through.
        return bool(RESULT_REFUNDED.search(result)), bool(RESULT_APPROVED.search(result))
    statuses = {
        item.return_request.status
        for order in orders
        for item in order.items
        if item.return_request is not None
    }
    refunded = ReturnStatus.REFUNDED in statuses
    return refunded, refunded or ReturnStatus.APPROVED in statuses


def _claims(pattern: re.Pattern[str], reply: str) -> bool:
    """True if the pattern appears as a plain statement, not negated or as a condition."""
    for match in pattern.finditer(reply):
        before = SENTENCE_END.split(reply[: match.start()])[-1]
        after = SENTENCE_END.split(reply[match.start() :])[0]
        # "You'll get your refund once a manager approves it" is a condition, wherever
        # the condition word sits in the sentence.
        if CONDITION.search(before + after):
            continue
        # "Not a problem, your refund was approved" is still a claim: only the words of
        # the claim's own clause can negate it.
        clause = CLAUSE_END.split(before)[-1]
        nearby = " ".join(clause.split()[-NEGATION_WORDS:])
        if NEGATION.search(nearby):
            continue
        return True
    return False

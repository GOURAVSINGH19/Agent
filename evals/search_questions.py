"""The policy questions that check_search and check_gate ask, and the passages that answer them.

This file loads no database code, so check_gate can run without a settings file.
"""

# Each question and the passage that answers it. Where two passages both answer, either counts.
QUESTIONS: list[tuple[str, str | tuple[str, ...]]] = [
    ("How long do I have to send something back?", "Returns"),
    ("I wore it once, will you still take it?", "Returns"),
    ("What counts as good condition?", "Returns"),
    ("Does the return window start when it was delivered?", "Returns"),
    ("How do I send something back?", "How to start a return"),
    ("What do you need from me to begin a return?", "How to start a return"),
    ("Do I have to pay to post it back to you?", "Return shipping"),
    ("Is there a free return label?", "Return shipping"),
    ("Can I return a gift card?", "Items we cannot take back"),
    ("I bought it on another website, can I return it to you?", "Items we cannot take back"),
    ("The lamp arrived smashed", "Damaged, faulty or wrong items"),
    ("You sent me the wrong colour", "Damaged, faulty or wrong items"),
    ("My headphones stopped working after a week", "Damaged, faulty or wrong items"),
    ("Will the money go to my card?", ("Refunds", "Store credit and gift cards")),
    ("Why does a manager need to check my refund?", "Refunds"),
    ("Do I get back the full price?", "Refunds"),
    ("When do I get my money?", "Refund timing"),
    ("It's been a week and the refund isn't on my statement", "Refund timing"),
    ("My card expired, where does the refund go?", "Refund timing"),
    ("Can I get store credit instead of cash?", "Store credit and gift cards"),
    ("Can I turn my gift card balance into cash?", "Store credit and gift cards"),
    ("Can I swap this for a bigger size?", "Exchanges"),
    ("I opened the coffee and don't like the taste", "Exchanges"),
    ("I got this as a present, can I return it?", "Gifts"),
    ("Will my friend find out how much the gift cost?", "Gifts"),
    ("Can I cancel my order?", "Changing or cancelling an order"),
    ("I need to change the address on an order I just placed", "Changing or cancelling an order"),
    ("How long does delivery take?", "Shipping and delivery"),
    ("Is shipping free?", "Shipping and delivery"),
    ("Where is my package?", "Order tracking"),
    ("Has my parcel shipped yet?", "Order tracking"),
    ("It says delivered but nothing came", "Lost or late parcels"),
    ("The tracking hasn't updated in over a week", "Lost or late parcels"),
    ("The price went down the day after I bought it", "Price changes and promotions"),
    ("I forgot to use my discount code", "Price changes and promotions"),
    ("Is there a limit on how many things I can return?", "Fair use of returns"),
    ("Can I use the tent for one trip and send it back?", "Fair use of returns"),
    ("Can you tell me what my husband ordered?", "Your data and privacy"),
    ("Should I give you my card number?", "Your data and privacy"),
    ("Can I talk to a human?", "Talking to a person"),
    ("This is useless, get me a real person", "Talking to a person"),
]

# Questions about a rule that only one store's policy has.
ONLY_AT = {"Can I use the tent for one trip and send it back?": "pine"}


def questions_for(store: str) -> list[tuple[str, tuple[str, ...]]]:
    """The questions asked at this store, each with every heading that counts as right."""
    return [
        (question, (right,) if isinstance(right, str) else right)
        for question, right in QUESTIONS
        if ONLY_AT.get(question, store) == store
    ]

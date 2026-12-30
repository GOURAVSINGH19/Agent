"""Catches a policy text that promises other limits than the rules use.

The rules in app/policy/rules.py decide, but customers read the policy. If the text says
30 days while the store's limit is 14, the agent would quote one and do the other.
"""

import re

from app.policy.files import split_policy
from app.policy.rules import StorePolicy

DAYS = re.compile(r"\b(\d+) days\b")
DOLLARS = re.compile(r"\$(\d[\d,]*)(?:\.(\d\d))?")


def _cents(match: re.Match[str]) -> int:
    return int(match.group(1).replace(",", "")) * 100 + int(match.group(2) or 0)


def policy_mismatches(text: str, policy: StorePolicy) -> list[str]:
    """What in the policy text disagrees with the limits. Empty when they agree.

    Only the parts that state the limits are read: "Returns" for the days, "Refunds" for
    the automatic refund limit. Other parts may name other numbers, such as 7 days to post
    a parcel.
    """
    problems = []
    for heading, content in split_policy(text):
        if heading.lower() == "returns":
            for days in {int(found) for found in DAYS.findall(content)}:
                if days != policy.return_window_days:
                    problems.append(
                        f'"Returns" says {days} days, but the return window is '
                        f"{policy.return_window_days} days"
                    )
        elif heading.lower() == "refunds":
            limit = policy.auto_refund_limit_cents
            for cents in {_cents(found) for found in DOLLARS.finditer(content)}:
                if cents != limit:
                    problems.append(
                        f'"Refunds" says ${cents / 100:,.2f}, but automatic refunds go up '
                        f"to ${limit / 100:,.2f}"
                    )
    return sorted(problems)

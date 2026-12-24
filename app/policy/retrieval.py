
from functools import lru_cache
from pathlib import Path

"""Policy search (build step 3).

To build: split each file in stores/ by heading and embed the parts into PolicyChunk with
that store's id. Search must filter by store_id, so a customer is never told another
store's policy.
"""

"""Finds the policy text for a question.

For now this returns the store's whole policy, which is short. Build step 3 replaces it
with a search that returns only the passages that fit the question.
"""

POLICY_FOLDER = Path(__file__).with_name("stores")


@lru_cache
def load_policy(store_slug: str) -> str:
    return (POLICY_FOLDER / f"{store_slug}.md").read_text(encoding="utf-8")

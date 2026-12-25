import pytest
from sqlalchemy import func, select

from app.db.models import PolicyChunk
from app.db.session import AdminSession
from app.policy.index import index_policies, split_policy
from app.policy.retrieval import PASSAGES, search_policy, search_text
from tests.fakes import FakeEmbedder

HARBOR, PINE = 1, 2


def test_a_policy_is_split_at_each_heading():
    text = "# Shop policy\n\n## Returns\nWithin 30 days.\n\n## Refunds\nTo your card.\n"
    assert split_policy(text) == [("Returns", "Within 30 days."), ("Refunds", "To your card.")]


def test_the_search_text_is_the_last_two_customer_messages():
    history = [
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi, how can I help?"},
        {"role": "user", "content": "Can I return a shirt?"},
        {"role": "assistant", "content": "Yes, within 30 days."},
        {"role": "user", "content": "And for shoes?"},
    ]
    assert search_text(history) == "Can I return a shirt?\nAnd for shoes?"


async def test_the_best_passage_comes_first(database):
    found = await search_policy(FakeEmbedder(), HARBOR, "the original payment method for refunds")
    assert found[0].heading == "Refunds"
    assert len(found) == PASSAGES


async def test_a_search_never_returns_another_stores_policy(database):
    # This is Pine's own text, so without the store filter Pine's passage would win.
    text = "Returns\nItems can be returned if they were bought less than 14 days ago"
    found = await search_policy(FakeEmbedder(), HARBOR, text)
    assert {passage.store_id for passage in found} == {HARBOR}
    assert "30 days" in found[0].content

    found = await search_policy(FakeEmbedder(), PINE, text)
    assert {passage.store_id for passage in found} == {PINE}
    assert "14 days" in found[0].content


async def test_indexing_again_does_not_make_copies(database):
    async def count():
        async with AdminSession() as session:
            return await session.scalar(select(func.count()).select_from(PolicyChunk))

    before = await count()
    assert await index_policies(FakeEmbedder()) == before == await count()


async def test_a_store_without_passages_is_an_error(database):
    with pytest.raises(LookupError):
        await search_policy(FakeEmbedder(), 999, "returns")

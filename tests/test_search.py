import pytest
from sqlalchemy import func, select

from app.db.models import PolicyChunk
from app.db.session import AdminSession
from app.policy.index import index_policies, split_policy
from app.policy.retrieval import (
    CANDIDATES,
    PASSAGES,
    Search,
    find_policy,
    fuse,
    search_policy,
    search_text,
)
from tests.fakes import FakeEmbedder, FakeReranker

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


def test_fusion_puts_what_both_searches_like_first():
    # 7 is only second in each ranking, but beats each ranking's own winner.
    assert fuse([[1, 7, 2], [3, 7, 4]])[0] == 7


def test_fusion_keeps_a_passage_only_one_search_found():
    assert set(fuse([[1, 2], [3]])) == {1, 2, 3}


def test_fusion_breaks_ties_in_favour_of_the_first_ranking():
    assert fuse([[1, 2], [2, 1]]) == [1, 2]


async def test_the_best_passage_comes_first(database):
    found = await search_policy(FakeEmbedder(), HARBOR, "the original payment method for refunds")
    assert found[0].heading == "Refunds"
    assert len(found) == PASSAGES


async def test_a_search_never_returns_another_stores_policy(database):
    # This is Pine's own text, so without the store filter Pine's passage would win.
    text = "Returns\nItems can be returned if they were bought less than 14 days ago"
    found = await search_policy(FakeEmbedder(), HARBOR, text)
    assert {passage.store_id for passage in found} == {HARBOR}
    assert not any("14 days" in passage.content for passage in found)

    found = await search_policy(FakeEmbedder(), PINE, text)
    assert {passage.store_id for passage in found} == {PINE}
    assert "14 days" in found[0].content


@pytest.mark.parametrize("search", list(Search))
async def test_every_search_finds_the_passage_named_by_its_words(database, search):
    found = await search_policy(FakeEmbedder(), HARBOR, "store credit", search)
    assert found[0].heading == "Store credit and gift cards"


async def test_a_word_search_with_no_real_words_finds_nothing(database):
    assert await search_policy(FakeEmbedder(), HARBOR, "the and of", Search.WORDS) == []


async def test_a_word_search_stems_words(database):
    # "parcels" and "delivered" are stored as "parcel" and "deliv", so other forms match too.
    found = await search_policy(FakeEmbedder(), HARBOR, "parcel delivering", Search.WORDS)
    assert found[0].heading == "Lost or late parcels"


class PickyReranker:
    """Likes one heading best and remembers how many passages it was shown."""

    def __init__(self, favourite):
        self.favourite, self.shown = favourite, 0

    async def score(self, question, passages):
        self.shown = len(passages)
        return [1.0 if p.startswith(self.favourite + "\n") else 0.0 for p in passages]


async def test_the_reranker_decides_the_order(database):
    question = "the original payment method for refunds"
    reranker = PickyReranker("Refund timing")
    found = await search_policy(FakeEmbedder(), HARBOR, question, reranker=reranker)
    assert found[0].heading == "Refund timing"
    assert reranker.shown == CANDIDATES
    assert len(found) == PASSAGES


async def test_the_reranker_keeps_the_search_order_for_ties(database):
    question = "the original payment method for refunds"
    reranker = PickyReranker("No such heading")
    found = await search_policy(FakeEmbedder(), HARBOR, question, reranker=reranker)
    plain = await search_policy(FakeEmbedder(), HARBOR, question)
    assert [p.id for p in found] == [p.id for p in plain]


async def test_a_reranked_search_finds_the_right_passage(database):
    found = await search_policy(FakeEmbedder(), HARBOR, "store credit", reranker=FakeReranker())
    assert found[0].heading == "Store credit and gift cards"


async def test_the_best_reranker_score_is_returned(database):
    reranker = PickyReranker("Refund timing")
    found = await find_policy(FakeEmbedder(), HARBOR, "refunds", reranker=reranker)
    assert (found.passages[0].heading, found.top_score) == ("Refund timing", 1.0)


async def test_without_a_reranker_there_is_no_score(database):
    found = await find_policy(FakeEmbedder(), HARBOR, "refunds")
    assert found.top_score is None and len(found.passages) == PASSAGES


async def test_indexing_again_does_not_make_copies(database):
    async def count():
        async with AdminSession() as session:
            return await session.scalar(select(func.count()).select_from(PolicyChunk))

    before = await count()
    assert await index_policies(FakeEmbedder()) == before == await count()


async def test_a_store_without_passages_is_an_error(database):
    with pytest.raises(LookupError):
        await search_policy(FakeEmbedder(), 999, "returns")

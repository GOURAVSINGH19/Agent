# Chapter 3: policy search

Right now, every customer message sends the store's whole policy to the model. That is fine for a short page. A real store has return rules, shipping rules, warranties and a long FAQ. Sending all of that each time is slow and costs more, and the model can miss the one line that matters.

At the end of this chapter, the app finds the few parts of the policy that fit the question, and sends only those. You write about 100 lines in three files, and connect them in three more.

**What you build**

```
When the policy changes (you run a command)

  harbor.md --> split at each heading --> numbers for each part --> database


When a customer asks something

  "When do I get my money?" --> numbers --> the 3 closest parts of THIS store --> prompt
```

## The one new idea: embeddings

The customer writes "When do I get my money?". The policy says "Refunds go back to the original payment method". These two share no important words, so a normal text search finds nothing.

An **embedding model** solves this. It turns a text into a list of numbers, and texts with a similar meaning get similar numbers. You can picture the numbers as a place on a map: "money back" and "refund" are neighbours, and "blue shirt" is in another town. Ours gives 384 numbers for each text, so it is a map with 384 directions instead of two.

Searching is then simple: turn the question into numbers, and take the parts of the policy that are closest.

This model is **not** the one that writes replies. It cannot write at all. It is small and free, and it runs on your own computer.

## Before you start

Finish chapter 2 and commit it. This should say `nothing to commit, working tree clean`:

```powershell
git status
```

Then make a new branch, start the database and check that everything passes:

```powershell
git switch -c step-3-search
```

```powershell
docker compose up -d --wait
```

```powershell
uv run pytest -q
```

You should see `48 passed`.

If the API from chapter 2 is still running, stop it with Ctrl+C. The chat will not work between part 4 and part 7, because you are changing pieces that belong together.

## Part 1: install the model runner

`fastembed` is a Python package that downloads and runs small embedding models:

```powershell
uv add fastembed
```

The model file is 67 MB, and we will keep it in a folder called `models`. It must not go into Git, because everyone who copies the project would have to download it, and it can always be downloaded again.

**`.gitignore`** (add this line at the end)

```
/models/
```

The first `/` means "only the `models` folder in the main folder". Your file `app/db/models.py` is not affected.

## Part 2: text into numbers

**`app/policy/embeddings.py`** (new file)

```python
"""Turns text into numbers that carry its meaning, with a small model on this computer."""

import asyncio
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Protocol

MODEL = "BAAI/bge-small-en-v1.5"  # returns 384 numbers, the same as EMBEDDING_DIM
MODEL_FOLDER = Path(__file__).parents[2] / "models"


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one list of numbers for each text, in the same order."""
        ...


class LocalEmbedder:
    @cached_property
    def _model(self):
        # Imported and loaded on first use, because both take a few seconds.
        from fastembed import TextEmbedding

        return TextEmbedding(MODEL, cache_dir=str(MODEL_FOLDER))

    def _embed(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # The model keeps the processor busy, so it runs in a thread beside the server.
        return await asyncio.to_thread(self._embed, texts)


@lru_cache
def get_embedder() -> Embedder:
    return LocalEmbedder()
```

**How it works**

- `Embedder` is a `Protocol`, the same idea as `LLM` in `app/llm/client.py`. The rest of the app knows only this description, so tests can use a fake one, and you can change the model in one file.
- `@cached_property` runs `_model` the first time someone asks for it, and then keeps the result. Loading takes a few seconds, so we want it once, and only when it is needed.
- `asyncio.to_thread` matters. `await` helps when we *wait* for something, such as a database. Here the processor is *working*, and that would stop the server for everyone. A thread lets the work happen beside the server.
- `.tolist()` turns the result into a normal Python list, which the database code understands.

**Check.** The first run downloads the model, so give it a minute. Start `uv run python`:

```python
import asyncio
from app.policy.embeddings import get_embedder

a, b, c = asyncio.run(
    get_embedder().embed(
        ["When do I get my money?", "Refunds go to your card", "The shirt is blue"]
    )
)
len(a), a[:3]
sum(x * y for x, y in zip(a, b))
sum(x * y for x, y in zip(a, c))
```

You may see warnings about "symlinks" and "unauthenticated requests". Both are harmless.

You should see `384` and three small numbers. The last two lines measure how close two texts are, and a higher number means closer. The money question should score about 0.69 with the refund sentence, and only about 0.45 with the shirt sentence.

Look at those numbers again. The shirt sentence does not score 0, although it has nothing to do with money. That is normal for this model. So we never ask "is this score good?". We only ask "which part scores best?".

## Part 3: split the policy and save it

The table `policy_chunks` has been in your database since the first migration, waiting for this. A "chunk" is one part of a longer text. This script fills it.

**`app/policy/index.py`** (new file)

```python
"""Splits each store's policy into passages and saves them with their embeddings.

Run it again after every change to a policy file:
uv run python -m app.policy.index
"""

import asyncio
from pathlib import Path

from sqlalchemy import delete, select

from app.db.models import PolicyChunk, Store
from app.db.session import SessionLocal, engine
from app.policy.embeddings import Embedder, get_embedder

POLICY_FOLDER = Path(__file__).with_name("stores")


def split_policy(text: str) -> list[tuple[str, str]]:
    """Return a (heading, content) pair for each `## ` part of a policy file."""
    parts = []
    for part in ("\n" + text).split("\n## ")[1:]:
        heading, _, content = part.partition("\n")
        parts.append((heading.strip(), content.strip()))
    return parts


async def index_policies(embedder: Embedder) -> int:
    """Replace the saved passages of every store. Returns how many were saved."""
    total = 0
    async with SessionLocal() as session:
        for store in (await session.scalars(select(Store))).all():
            text = (POLICY_FOLDER / f"{store.slug}.md").read_text(encoding="utf-8")
            parts = split_policy(text)
            vectors = await embedder.embed([f"{heading}\n{content}" for heading, content in parts])

            await session.execute(delete(PolicyChunk).where(PolicyChunk.store_id == store.id))
            session.add_all(
                PolicyChunk(store_id=store.id, heading=heading, content=content, embedding=vector)
                for (heading, content), vector in zip(parts, vectors, strict=True)
            )
            total += len(parts)
        await session.commit()
    return total


async def main() -> None:
    total = await index_policies(get_embedder())
    await engine.dispose()
    print(f"Saved {total} policy passages")


if __name__ == "__main__":
    asyncio.run(main())
```

**How it works**

- `split_policy` cuts the text at each `## ` heading. A heading and its text belong together, so each part makes sense on its own. If we cut every 500 letters instead, a rule could be cut in half.
- We embed the heading **and** the content. The heading says what the text is about, which helps the search.
- The script deletes a store's old parts and adds the new ones. Everything is saved by the one `commit()` at the end. If something fails halfway, nothing changes, and customers are still answered from the old policy.
- `zip(..., strict=True)` raises an error if there are not exactly as many vectors as parts. Without it, a missing one would be skipped silently.

**Check.** Fill the table:

```powershell
uv run python -m app.policy.index
```

It should say `Saved 10 policy passages`: two stores with five parts each. Run it again. It should still say 10, not 20.

Now look at the real rows:

```powershell
docker exec support-agent-db-1 psql -U support -d support -c "select store_id, heading, vector_dims(embedding) from policy_chunks order by id"
```

**Remember this command.** When you change a policy file, customers see the old rules until you run the index again.

## Part 4: search

**`app/policy/retrieval.py`** (replace the whole file)

```python
"""Finds the policy passages that fit what the customer is asking."""

from sqlalchemy import select

from app.db.models import PolicyChunk
from app.db.session import SessionLocal
from app.llm.client import ChatMessage
from app.policy.embeddings import Embedder

PASSAGES = 3


def search_text(history: list[ChatMessage]) -> str:
    """The customer's last two messages, so that "And for shoes?" keeps its subject."""
    said = [message["content"] for message in history if message["role"] == "user"]
    return "\n".join(said[-2:])


async def search_policy(embedder: Embedder, store_id: int, text: str) -> list[PolicyChunk]:
    """The passages of this one store that are closest in meaning to `text`, best first."""
    [vector] = await embedder.embed([text])
    async with SessionLocal() as session:
        passages = await session.scalars(
            select(PolicyChunk)
            .where(PolicyChunk.store_id == store_id)
            .order_by(PolicyChunk.embedding.cosine_distance(vector))
            .limit(PASSAGES)
        )
        found = list(passages)
    if not found:
        raise LookupError(f"Store {store_id} has no policy passages. Run app.policy.index")
    return found
```

**How it works**

- `.where(PolicyChunk.store_id == store_id)` is the most important line in this chapter. Harbor's and Pine's return rules are almost the same text, so their numbers are almost the same too. Without this line, a Harbor customer could be told Pine's 14 days, and it would look completely right.
- `cosine_distance` measures how far apart two lists of numbers are. The database does this sorting for us, thanks to the pgvector extension.
- `search_text` joins the last **two** customer messages. "And after 20 days?" means nothing alone. Together with "Can I return a jacket?" it does.
- The numbers are made before the database session opens. This is the same lesson as in chapter 2: do not hold a connection while you do something slow.
- An empty result is an error, not an empty list. It means that someone forgot to run the index, and we want to hear about it.

**Check.** In `uv run python`:

```python
import asyncio
from app.policy.embeddings import get_embedder
from app.policy.retrieval import search_policy

found = asyncio.run(search_policy(get_embedder(), 2, "Can I swap this for a bigger size?"))
[p.heading for p in found]
```

`Exchanges` should come first. The question does not contain the word "exchange".

## Part 5: give the passages to the Q&A agent

The prompt text stays the same. Only the way we fill it changes: `build_prompt` now gets a list of passages instead of one long text.

**`app/agents/qa.py`** (two changes)

Change the import of `Order` to this:

```python
from app.db.models import Order, PolicyChunk
```

Then replace the whole `build_prompt` function:

```python
def build_prompt(
    store_name: str, passages: list[PolicyChunk], orders: list[Order], now: datetime
) -> str:
    policy = "\n\n".join(f"## {p.heading}\n{p.content}" for p in passages)
    return QA_PROMPT.format(
        store_name=store_name, policy=policy, orders=describe_orders(orders, now)
    )
```

**How it works.** Each passage gets its heading back, so the model can see where one rule ends and the next begins.

The line "If they do not contain the answer, say that you do not know" in the prompt is now more important than before. The search can miss, and an honest "I don't know" is better than a guess.

## Part 6: search between the router and the reply

**`app/agents/support.py`** (replace the whole file)

```python
"""Answers one customer message: router, then policy search, then the Q&A agent or a person."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

from app.agents import qa
from app.agents.router import choose_route
from app.db.models import Order, Route, User
from app.llm.client import LLM, ChatMessage
from app.policy.embeddings import Embedder
from app.policy.retrieval import search_policy, search_text

logger = logging.getLogger(__name__)

ACKNOWLEDGEMENT = "Let me check that for you.\n\n"
HANDOVER = "I'm passing this chat to a person on our team. They will reply here."


@dataclass
class Turn:
    """What happened while answering one message. Filled in as the answer streams."""

    route: Route | None = None
    reply: str = ""


async def answer(
    llm: LLM,
    embedder: Embedder,
    turn: Turn,
    user: User,
    orders: list[Order],
    history: list[ChatMessage],
) -> AsyncIterator[str]:
    yield ACKNOWLEDGEMENT
    try:
        turn.route = await choose_route(llm, history)
        if turn.route is not Route.HUMAN:
            passages = await search_policy(embedder, user.store_id, search_text(history))
            prompt = qa.build_prompt(user.store.name, passages, orders, datetime.now(UTC))
            async for text in qa.reply(llm, prompt, history):
                turn.reply += text
                yield text
    except Exception:
        # Whatever broke, the customer must not be left with a dead chat.
        logger.exception("Could not answer, so passing the chat to a person")
        turn.route = Route.HUMAN

    if turn.route is Route.HUMAN or not turn.reply.strip():
        turn.route = Route.HUMAN
        text = f"\n\n{HANDOVER}" if turn.reply else HANDOVER
        turn.reply += text
        yield text
```

**How it works**

- There are two new lines in the middle: search, then build the prompt. In chapter 2 the prompt was built in `chat.py`. It had to move, because now it needs the search result.
- The search is **inside** the `try`. If the model file is missing or the index is empty, the customer is passed to a person instead of seeing an error. You already built that safety net, and now it protects one more step.
- The search runs after the acknowledgement, so the customer still sees text at once.
- If the route is `human`, there is no search, because nobody needs the result.
- The store is `user.store_id`, from the signed-in user. It is never taken from the message.

## Part 7: connect it to the chat

**`app/api/chat.py`** (replace the whole file)

```python
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.support import Turn, answer
from app.api.auth import CurrentUser, Session
from app.api.orders import all_owned_orders
from app.db.models import Conversation, ConversationStatus, Message, Order, Route, Sender, User
from app.db.session import SessionLocal
from app.llm.client import LLM, ChatMessage, get_llm
from app.policy.embeddings import Embedder, get_embedder

router = APIRouter(prefix="/conversations", tags=["chat"])

WAITING = "Your message was added to the chat. A person on our team will reply here."


class ConversationOut(BaseModel):
    id: uuid.UUID


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@router.post("", status_code=201)
async def start_conversation(user: CurrentUser, session: Session) -> ConversationOut:
    conversation = Conversation(store_id=user.store_id, user_id=user.id)
    session.add(conversation)
    await session.commit()
    return ConversationOut(id=conversation.id)


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: MessageIn,
    user: CurrentUser,
    session: Session,
    llm: Annotated[LLM, Depends(get_llm)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
) -> Response:
    """Save the customer's message and stream the reply back as plain text."""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found")

    session.add(_message(conversation, Sender.CUSTOMER, body.content))
    await session.commit()

    if conversation.status is not ConversationStatus.ACTIVE:
        return PlainTextResponse(WAITING)

    history = await _load_history(session, conversation)
    orders = await all_owned_orders(session, user)
    # Give the database connection back now. The model can take seconds to answer, and
    # a busy store would otherwise run out of connections.
    await session.close()
    reply = _stream_and_save(llm, embedder, conversation, user, orders, history)
    return StreamingResponse(reply, media_type="text/plain")


def _message(conversation: Conversation, sender: Sender, content: str) -> Message:
    return Message(
        store_id=conversation.store_id,
        conversation_id=conversation.id,
        sender=sender,
        content=content,
    )


async def _load_history(session: AsyncSession, conversation: Conversation) -> list[ChatMessage]:
    rows = await session.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
    )
    return [
        {"role": "user" if m.sender is Sender.CUSTOMER else "assistant", "content": m.content}
        for m in rows
    ]


async def _stream_and_save(
    llm: LLM,
    embedder: Embedder,
    conversation: Conversation,
    user: User,
    orders: list[Order],
    history: list[ChatMessage],
) -> AsyncIterator[str]:
    turn = Turn()
    async for text in answer(llm, embedder, turn, user, orders, history):
        yield text

    changes: dict = {"route": turn.route}
    if turn.route is Route.HUMAN:
        changes["status"] = ConversationStatus.WAITING_FOR_HUMAN
    async with SessionLocal() as session:
        session.add(_message(conversation, Sender.AGENT, turn.reply.strip()))
        await session.execute(
            update(Conversation).where(Conversation.id == conversation.id).values(**changes)
        )
        await session.commit()
```

**How it works**

- `embedder` arrives through `Depends(get_embedder)`, exactly like `llm`.
- `send_message` became shorter. It loads the history and the orders, and leaves the prompt to `support.py`.
- `user` and `orders` are still usable after `session.close()`, because everything we need from them was already loaded.

## Part 8: test it

As in chapter 2, the tests use a fake model. This time it is a small embedder that needs no download.

**`tests/fakes.py`** (new file)

```python
import re
import zlib


class FakeEmbedder:
    """Stands in for the real model: texts that share words get similar numbers."""

    async def embed(self, texts):
        return [self._vector(text) for text in texts]

    def _vector(self, text):
        vector = [0.0] * 384
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % 384] += 1.0
        return vector


class BrokenEmbedder:
    async def embed(self, texts):
        raise RuntimeError("the model file is missing")
```

`FakeEmbedder` gives each word its own place in the list and counts the words. Texts that share words get similar numbers. It understands no meaning at all, but it is enough to test the code *around* the model.

**`tests/conftest.py`** (three changes)

Add these imports **directly under** `from app.main import app`, not at the top of the file:

```python
from app.policy.embeddings import get_embedder  # noqa: E402
from app.policy.index import index_policies  # noqa: E402
from tests.fakes import FakeEmbedder  # noqa: E402
```

The position matters. The line `os.environ["DATABASE_URL"] = ...` near the top switches the tests to their own database, and `app/db/session.py` reads that setting once, when it is first imported. An `app` import above that line makes the tests use your **real** development database. You then see many errors like `Event loop is closed`.

Replace the `database` fixture, so the test database has passages too:

```python
@pytest.fixture(scope="session")
def database() -> None:
    asyncio.run(_recreate_database())
    command.upgrade(Config("alembic.ini"), "head")
    asyncio.run(seed())
    asyncio.run(index_policies(FakeEmbedder()))
```

Replace the `api` fixture, so no test ever loads the real model:

```python
@pytest.fixture
async def api(database):
    app.dependency_overrides[get_embedder] = FakeEmbedder
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
```

**`tests/test_chat.py`** (three changes)

Add these imports under `from app.main import app`:

```python
from app.policy.embeddings import get_embedder
from tests.fakes import BrokenEmbedder
```

Replace the whole test `test_the_prompt_holds_only_this_stores_data`. Only the two messages are different: "Hi" does not find the return rules any more, so the test has to ask about them.

```python
async def test_the_prompt_holds_only_this_stores_data(use_llm, chat):
    llm = use_llm(FakeLLM())
    _, send = await chat(MAYA)
    await send("Can items be returned?")
    harbor = llm.prompts[-1]
    assert "Harbor Goods" in harbor and "less than 30 days" in harbor
    assert "Cotton T-shirt" in harbor and "bought 5 days ago" in harbor
    assert "Rain jacket" not in harbor  # Pine's order 1001
    assert "Backpack" not in harbor  # Sam's order

    _, send = await chat(PINE_MAYA)
    await send("Can items be returned?")
    pine = llm.prompts[-1]
    assert "Pine Outfitters" in pine and "less than 14 days" in pine
    assert "Rain jacket" in pine and "Cotton T-shirt" not in pine
```

Add this test at the end of the file:

```python
async def test_a_failed_search_goes_to_a_person(use_llm, chat):
    app.dependency_overrides[get_embedder] = BrokenEmbedder
    use_llm(FakeLLM())
    _, send = await chat(MAYA)
    assert await send("Can I return this?") == ACKNOWLEDGEMENT + HANDOVER
```

**`tests/test_search.py`** (new file)

```python
import pytest
from sqlalchemy import func, select

from app.db.models import PolicyChunk
from app.db.session import SessionLocal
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
        async with SessionLocal() as session:
            return await session.scalar(select(func.count()).select_from(PolicyChunk))

    before = await count()
    assert await index_policies(FakeEmbedder()) == before == await count()


async def test_a_store_without_passages_is_an_error(database):
    with pytest.raises(LookupError):
        await search_policy(FakeEmbedder(), 999, "returns")
```

**How it works.** `test_a_search_never_returns_another_stores_policy` is the test to remember. It searches Harbor with Pine's own words, which is the worst case, and Pine's text must still not come back.

**Check**

```powershell
uv run ruff check --fix .
```

```powershell
uv run ruff format .
```

```powershell
uv run pytest -q
```

You should see `55 passed`.

## Part 9: measure the real search

The tests prove that the code works. They say nothing about how good the search is, because their model is fake. This script asks the real one 12 questions for each store.

**`evals/check_search.py`** (new file)

```python
"""Asks the policy search real questions and prints where the right passage was found.

This uses the free local model, so it costs nothing.
Run: uv run python -m evals.check_search
"""

import asyncio

from sqlalchemy import select

from app.db.models import Store
from app.db.session import SessionLocal, engine
from app.policy.embeddings import get_embedder
from app.policy.retrieval import PASSAGES, search_policy

QUESTIONS = [
    ("How long do I have to send something back?", "Returns"),
    ("I wore it once, will you still take it?", "Returns"),
    ("What counts as good condition?", "Returns"),
    ("When do I get my money?", "Refunds"),
    ("Will the money go to my card?", "Refunds"),
    ("Why does a manager need to check my refund?", "Refunds"),
    ("Can I get store credit instead of cash?", "Refunds"),
    ("Can I swap this for a bigger size?", "Exchanges"),
    ("I opened the coffee and don't like the taste", "Exchanges"),
    ("Where is my package?", "Order tracking"),
    ("Has my parcel shipped yet?", "Order tracking"),
    ("Can I talk to a human?", "Talking to a person"),
]


async def main() -> None:
    first = found = 0
    async with SessionLocal() as session:
        stores = (await session.scalars(select(Store).order_by(Store.id))).all()
    for store in stores:
        for question, expected in QUESTIONS:
            passages = await search_policy(get_embedder(), store.id, question)
            headings = [passage.heading for passage in passages]
            first += headings[0] == expected
            found += expected in headings
            if headings[0] != expected:
                print(f"{store.slug}: {question}\n    wanted {expected}, got {headings}")
    total = len(stores) * len(QUESTIONS)
    print(f"Right passage first: {first} of {total}")
    print(f"Right passage in the best {PASSAGES}: {found} of {total}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
```

```powershell
uv run python -m evals.check_search
```

This costs nothing, because the model is on your computer. You should see something like this at the end:

```
Right passage first: 20 of 24
Right passage in the best 3: 24 of 24
```

So the best result alone is wrong 4 times out of 24, but the right passage is always in the best three. That is why `PASSAGES` is 3. We did not guess this number, we measured it.

Read the misses too. "I wore it once, will you still take it?" finds Exchanges first and Returns second. For a person that is a sensible mistake, since both rules talk about the condition of the item.

## Part 10: try it in the browser

Start the API the way you did in part 10 of chapter 2, and the web page in a second terminal:

```powershell
uv run --env-file .env uvicorn app.main:app --reload --reload-dir app --port 8000
```

```powershell
npm --prefix web run dev
```

Open http://localhost:5173 and try these. The first reply after a start takes a few seconds longer, because the model is loading.

| Sign in as | Write | You should see |
|---|---|---|
| Maya, Harbor | When do I get my money back? | Back to the original payment method. The policy gives no time, so it should not invent one |
| Maya, Pine | Can I return a jacket? | Less than 14 days, in good condition |
| Maya, Pine | And after 20 days? (in the same chat) | No, it is too late |
| Maya, Harbor | Can I swap opened coffee? | No, opened food cannot be exchanged |
| Maya, Harbor | Do you sell gift cards? | It does not know, and offers a person |

If every message is passed to a person, read the error in the API terminal. `has no policy passages` means that you need to run the index from part 3.

## Part 11: save your work

Look at the list first. There must be no `.env` and no `models/` in it:

```powershell
git status
```

```powershell
git add .
```

```powershell
git commit -m "Add policy search"
```

In the README, tick step 3 of the build order.

## Break it on purpose

Undo each change afterwards with `git restore` and the file name.

1. In `retrieval.py`, remove the `.where(...)` line and run the tests. Three tests fail. What does each one tell you?
2. Set `PASSAGES = 1` and run `evals.check_search`. How many answers are now missing the right passage?
3. In `harbor.md`, change 30 days to 45, and ask the chat before you run the index. What does it say? Then run the index and ask again. After this one, restore `harbor.md` **and** run the index once more.

## Check that you understand it

1. Why does "When do I get my money?" find the part about refunds?
2. Why does the store filter matter more here than in a normal query?
3. You changed `pine.md`, but customers still get the old answer. What did you forget?
4. Why does the embedding run in a thread, while the call to the chat model does not need one?
5. The tests pass. Does that mean the search is good?

<details>
<summary>Answers</summary>

1. The model learned that these texts have a similar meaning, so their numbers are close together. No shared word is needed.
2. The policies of two stores are almost the same text. The wrong store's passage would score almost as well and would look right.
3. To run `uv run python -m app.policy.index`.
4. The embedding uses our own processor, which would block the server. The chat model runs on someone else's computer, and we only wait for it.
5. No. The tests use a fake model, so they check only the code. `evals.check_search` measures the search.

</details>

## Practice on your own

From easier to harder:

1. **Add a rule.** Write a `## Shipping costs` part for Harbor only, run the index, and ask both stores about it. Pine should not know the answer.
2. **More questions.** Add five questions to `check_search.py`, written the way real customers write, with typing mistakes. Does the score drop?
3. **A warning for forgotten updates.** Print a message when a policy file is different from what is saved in the database.

**Known limits**

- This model mainly understands English. For customers who write in other languages, choose another one. If it does not return 384 numbers, you also need a migration.
- Our two policies have five parts each, so sending three of them saves little today. The gain comes with real policies. Measure `PASSAGES` again when they grow.

Next is step 4, the return flow, where the agent does something for the customer for the first time.

Next: [chapter 4, the return flow](4-return-flow.md). Back to [chapter 2](2-router-and-replies.md).

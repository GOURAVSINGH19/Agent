"""Q&A agent (build step 2): the only agent that talks to the customer.

`reply` returns fixed text for now, so the chat works end to end without a model key.
To build: replace the body with `get_llm().stream_text(...)`.
"""

from collections.abc import AsyncIterator

from app.llm.client import ChatMessage

PLACEHOLDER = "Your message was saved. The support agent is not connected yet (build step 2)."


async def reply(history: list[ChatMessage]) -> AsyncIterator[str]:
    for word in PLACEHOLDER.split(" "):
        yield word + " "

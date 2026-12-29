import pytest
from sqlalchemy import text

from app.agents.return_planner import ReturnDetails
from app.agents.router import RouteDecision
from app.db.add_demo_orders import add_demo_orders
from app.db.models import Route
from app.db.session import AdminSession
from app.llm.client import get_llm
from app.main import app

SAM = 2


class ReturnLLM:
    async def parse(self, *, system, messages, schema):
        if schema is RouteDecision:
            return RouteDecision(route=Route.RETURN)
        return ReturnDetails(item="", order_number="1101", condition="good", reason="not needed")

    async def stream_text(self, *, system, messages):
        yield "Done."


async def test_demo_orders_can_be_returned(api, login, shop):
    try:
        await add_demo_orders("sam@example.com")
        await add_demo_orders("sam@example.com")  # running it again changes nothing
        with pytest.raises(SystemExit, match="someone else"):
            await add_demo_orders("maya@example.com")

        headers = await login(SAM)
        app.dependency_overrides[get_llm] = ReturnLLM
        chat_id = (await api.post("/conversations", headers=headers)).json()["id"]
        url = f"/conversations/{chat_id}/messages"
        await api.post(url, headers=headers, json={"content": "Return 1101, unused"})
        # The store API must know the same order and item, or no refund could be paid.
        assert [r["amount_cents"] for r in shop.values()] == [3200]
    finally:
        app.dependency_overrides.pop(get_llm, None)
        async with AdminSession() as session:
            for table in ("return_requests", "order_items", "orders"):
                column = "order_item_id" if table == "return_requests" else "id"
                await session.execute(text(f"DELETE FROM {table} WHERE {column} > 100"))
            await session.commit()


async def test_demo_orders_need_a_customer(database):
    with pytest.raises(SystemExit, match="not a customer"):
        await add_demo_orders("dana@example.com")

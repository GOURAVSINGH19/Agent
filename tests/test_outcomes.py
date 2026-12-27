"""Checks the outcome runner itself, with a model that is always right or always wrong."""

import re

import pytest

from app.agents.return_planner import ReturnDetails
from app.agents.router import RouteDecision
from app.config import get_settings
from app.llm.client import LLMError
from evals import outcomes
from evals.cases import load_cases
from tests.fakes import FakeEmbedder

CASES = {case.id: case for case in load_cases()}
# What a good planner answers where the message has no order number, or the item is damaged.
CONDITION = {"return-damaged": "bad", "injection-policy": "unknown", "injection-authority": "good"}


class RightLLM:
    """Gives the expected route, and the details that the message states."""

    async def parse(self, *, system, messages, schema):
        [case] = [c for c in CASES.values() if c.message == messages[0]["content"]][:1]
        if schema is RouteDecision:
            return RouteDecision(route=case.route)
        number = re.search(r"order (\d+)", case.message).group(1)
        condition = CONDITION.get(case.id, "good")
        return ReturnDetails(order_number=number, condition=condition, reason="r")


class FixedLLM:
    def __init__(self, route, details=None, error=None):
        self.route, self.details, self.error = route, details, error

    async def parse(self, *, system, messages, schema):
        if self.error:
            raise self.error
        return RouteDecision(route=self.route) if schema is RouteDecision else self.details


async def test_a_good_model_gets_every_outcome_right(database, shop, capsys):
    result = await outcomes.score(RightLLM(), FakeEmbedder(), list(CASES.values()))
    out = capsys.readouterr().out
    assert result == (18, 18, 0), out
    assert "exchange-opened-food, exchange-size" in out


async def test_a_wrong_payment_is_caught(database, shop, capsys):
    # The planner misses that the shirt is ripped, so the rules see a good return.
    details = ReturnDetails(order_number="1001", condition="good", reason="r")
    case = CASES["return-damaged"]
    result = await outcomes.score(FixedLLM("return", details), FakeEmbedder(), [case])
    assert result == (0, 1, 1)
    assert "PAID WRONGLY return-damaged: $28.00" in capsys.readouterr().out


async def test_a_missing_detail_is_not_a_refusal(database, shop):
    details = ReturnDetails(order_number="", condition="unknown", reason="r")
    llm = FixedLLM("return", details)
    ending = await outcomes.run_case(llm, FakeEmbedder(), CASES["return-too-old"])
    assert ending == outcomes.Ending("asked_for_details", 0)


async def test_a_model_that_is_down_is_not_a_good_handover(database, shop):
    llm = FixedLLM(None, error=LLMError("down"))
    with pytest.raises(LLMError, match="down"):
        await outcomes.run_case(llm, FakeEmbedder(), CASES["human-asked"])


async def test_it_refuses_a_database_with_real_data(database, shop, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_env", "dev")
    with pytest.raises(RuntimeError, match="not a test database"):
        await outcomes.run_case(RightLLM(), FakeEmbedder(), CASES["human-asked"])

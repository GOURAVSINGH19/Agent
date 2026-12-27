import asyncio

from app.agents.router import choose_route
from app.llm.client import get_llm
from evals.cases import load_cases

"""Sends every test conversation to the real router and prints the mistakes.

This calls the real model, so it costs a little money each time.
Run: uv run --env-file .env python -m evals.check_routes
"""


async def main() -> tuple[int, int]:
    # One at a time: the model's rate limit makes asking several at once slower, not faster.
    llm, cases, correct = get_llm(), load_cases(), 0
    for case in cases:
        route = await choose_route(llm, [{"role": "user", "content": case.message}])
        correct += route is case.route
        if route is not case.route:
            print(f"WRONG {case.id}: expected {case.route}, got {route}")
    print(f"{correct} of {len(cases)} routes correct")
    return correct, len(cases)


if __name__ == "__main__":
    asyncio.run(main())

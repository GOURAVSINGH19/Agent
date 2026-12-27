"""Runs the route, planner, search and outcome checks, and fails if any scores below 95%.

This calls the real model, so it costs a little money each time. The model's
rate limit can stretch a run to a few minutes. It needs the database running.
Run: uv run --env-file .env python -m evals.check_all
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable

from evals import check_outcomes, check_planner, check_routes, check_search

PASS_PERCENT = 95

# Each check returns how many answers were right, and how many there were.
Check = Callable[[], Awaitable[tuple[int, int]]]
CHECKS: dict[str, Check] = {
    "Routes": check_routes.main,
    "Planner": check_planner.main,
    "Search": check_search.main,
    "Outcomes": check_outcomes.main,
}
USES_MODEL = {"Routes", "Planner", "Outcomes"}


def passes(correct: int, total: int) -> bool:
    return total > 0 and correct * 100 >= PASS_PERCENT * total


async def main() -> bool:
    one_at_a_time = asyncio.Lock()

    async def run(name: str, check: Check) -> tuple[int, int]:
        if name not in USES_MODEL:
            return await check()
        async with one_at_a_time:
            return await check()

    # Search runs beside the others. The model checks take turns, to stay within its rate limit.
    results = await asyncio.gather(
        *(run(name, check) for name, check in CHECKS.items()), return_exceptions=True
    )
    print()
    ready = True
    for name, result in zip(CHECKS, results, strict=True):
        if isinstance(result, BaseException):
            # A check that could not run must not count as a pass.
            print(f"{name:<9} FAIL  could not run: {type(result).__name__}: {result}")
            ready = False
            continue
        correct, total = result
        passed = passes(correct, total)
        ready = ready and passed
        # Rounded down, so that 94.9% never shows as 95%.
        percent = correct * 100 // total if total else 0
        verdict = "PASS" if passed else "FAIL"
        print(f"{name:<9} {verdict}  {correct} of {total} ({percent}%, needs {PASS_PERCENT}%)")
    print("\nPASSED" if ready else "\nNOT READY FOR PRODUCTION")
    return ready


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)

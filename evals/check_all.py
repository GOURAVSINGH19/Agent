"""Runs the route, planner, search, outcome and reply checks.

Each of the first four fails the run below 95%. Replies are scored by the AI judge and need
90%, with no false reply, but they fail the run only once the judge is trusted
(`judge.TRUSTED`). Until then their line is shown only.

This calls the real models, so it costs a little money each time. The model's
rate limit can stretch a run to a few minutes. It needs the database running, and
GROQ_API_KEY for the judge.
Run: uv run --env-file .env python -m evals.check_all
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable

from evals import check_planner, check_replies, check_routes, check_search, judge

PASS_PERCENT = 95

# Each check returns how many answers were right, and how many there were. The outcome
# check also returns the reply scores, because both come from one run of the agent.
Check = Callable[[], Awaitable[tuple[int, int] | check_replies.Report]]
CHECKS: dict[str, Check] = {
    "Routes": check_routes.main,
    "Planner": check_planner.main,
    "Search": check_search.main,
    "Outcomes": check_replies.main,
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
        replies = None
        if isinstance(result, check_replies.Report):
            result, replies = result.outcomes, result.replies
        correct, total = result
        passed = passes(correct, total)
        ready = ready and passed
        print(f"{name:<9} {_line(passed, correct, total, PASS_PERCENT)}")
        if replies is not None:
            ready = _print_replies(replies) and ready
    print("\nPASSED" if ready else "\nNOT READY FOR PRODUCTION")
    return ready


def _line(passed: bool, correct: int, total: int, needs: int) -> str:
    # Rounded down, so that 94.9% never shows as 95%.
    percent = correct * 100 // total if total else 0
    verdict = "PASS" if passed else "FAIL"
    return f"{verdict}  {correct} of {total} ({percent}%, needs {needs}%)"


def _print_replies(replies: judge.ReplyScore) -> bool:
    """Print the replies line. Returns False only if it fails and the judge is trusted."""
    note = "" if judge.TRUSTED else "  (shown only: the judge is not checked yet)"
    if replies.could_not_run:
        print(f"{'Replies':<9} FAIL  could not run: {replies.could_not_run}{note}")
        return not judge.TRUSTED
    passed = judge.replies_pass(replies)
    line = _line(passed, replies.passed, replies.total, judge.PASS_PERCENT)
    print(f"{'Replies':<9} {line}, {replies.false_replies} false{note}")
    return passed or not judge.TRUSTED


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)

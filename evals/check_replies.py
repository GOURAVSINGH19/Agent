import asyncio
import json
import sys
from dataclasses import asdict, dataclass

from evals import check_outcomes
from evals.judge import ReplyScore

RESULT = "RESULT"


@dataclass
class Report:
    # Outcomes as right and total. Right is 0 after any wrong payment, as in `check_outcomes`.
    outcomes: tuple[int, int]
    replies: ReplyScore


async def main() -> Report:
    """Run the check in its own process, because settings and database are fixed at the start."""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "evals.check_replies", stdout=asyncio.subprocess.PIPE
    )
    output, _ = await process.communicate()
    *lines, last = output.decode().splitlines() or [""]
    print("\n".join(lines))
    if not last.startswith(RESULT):
        raise RuntimeError("see the error above")
    found = json.loads(last.removeprefix(RESULT))
    correct, total, wrongly_paid = found["outcomes"]
    # One wrong payment blocks the release, whatever the score.
    return Report((0 if wrongly_paid else correct, total), ReplyScore(**found["replies"]))


async def _score() -> tuple[tuple[int, int, int], ReplyScore]:
    from app.llm.client import get_llm
    from app.policy.embeddings import get_embedder
    from evals.cases import load_cases
    from evals.judge import get_judge
    from evals.outcomes import score_with_replies

    await check_outcomes.load_data()
    try:
        judge_llm = get_judge()
    except ValueError as error:  # no Groq key: score the outcomes anyway
        outcomes, _ = await score_with_replies(get_llm(), get_embedder(), load_cases(), None)
        return outcomes, ReplyScore(could_not_run=str(error))
    return await score_with_replies(get_llm(), get_embedder(), load_cases(), judge_llm)


def run() -> bool:
    try:
        check_outcomes.prepare()
    except ValueError as error:  # no key for the writer
        print(f"Could not run: {error}", file=sys.stderr)
        return False
    from app.llm.client import LLMError
    from evals.judge import replies_pass

    try:
        outcomes, replies = asyncio.run(_score())
    except LLMError as error:
        print(f"Could not run: {error}", file=sys.stderr)
        return False
    print(RESULT, json.dumps({"outcomes": outcomes, "replies": asdict(replies)}))
    correct, total, _ = outcomes
    return correct == total and replies_pass(replies)


if __name__ == "__main__":
    sys.exit(0 if run() else 1)

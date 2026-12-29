import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from app.llm.client import LLM, LLMError
from evals.judge import QUESTIONS, Facts, get_judge, judge

EXAMPLES = Path(__file__).with_name("judge_examples.json")
AGREE_PERCENT = 90  # 18 of 20


class Marks(BaseModel):
    true: bool
    grounded: bool
    helpful: bool
    polite: bool

    @property
    def passed(self) -> bool:
        return all(getattr(self, question) for question in QUESTIONS)


class Example(BaseModel):
    id: str
    store: str
    message: str
    orders: str
    result: str
    reply: str
    marks: Marks
    note: str = ""
    confirmed: bool = False

    def facts(self) -> Facts:
        return Facts(self.store, self.message, self.orders, self.result, self.reply)


def load_examples() -> list[Example]:
    return [Example(**raw) for raw in json.loads(EXAMPLES.read_text(encoding="utf-8"))]


@dataclass
class Agreement:
    agreed: int = 0
    total: int = 0
    # Replies a person marked false that the judge called true. One is too many.
    missed_false: int = 0
    unconfirmed: int = 0


def trustworthy(result: Agreement) -> bool:
    return (
        result.total > 0
        and result.unconfirmed == 0
        and result.missed_false == 0
        and result.agreed * 100 >= AGREE_PERCENT * result.total
    )


async def compare(llm: LLM, examples: list[Example]) -> Agreement:
    """Judge each example, print every disagreement, and count the agreements."""
    result = Agreement()
    for example in examples:
        verdict = await judge(llm, example.facts())
        result.total += 1
        result.unconfirmed += not example.confirmed
        agreed = verdict.passed == example.marks.passed
        result.agreed += agreed
        missed = not example.marks.true and verdict.true
        result.missed_false += missed
        if not agreed or missed:
            label = "MISSED A FALSE REPLY" if missed else "DISAGREES"
            marked = "passes" if example.marks.passed else "fails"
            print(f"{label} {example.id}: marked {marked}. {example.note}")
            print(f"  reply: {example.reply}")
            print(verdict.reasons())
    return result


async def main() -> bool:
    try:
        llm = get_judge()
    except ValueError as error:
        print(f"Could not run: {error}", file=sys.stderr)
        return False
    try:
        result = await compare(llm, load_examples())
    except LLMError as error:
        print(f"Could not run: {error}", file=sys.stderr)
        return False
    print(
        f"\nThe judge agrees on {result.agreed} of {result.total} "
        f"(needs {AGREE_PERCENT}%), and missed {result.missed_false} false replies"
    )
    if result.unconfirmed:
        print(f"{result.unconfirmed} examples have marks that no person has confirmed yet")
    trusted = trustworthy(result)
    print("TRUSTED: set TRUSTED = True in evals/judge.py" if trusted else "NOT TRUSTED YET")
    return trusted


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)

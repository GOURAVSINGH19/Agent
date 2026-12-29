"""Scores the confidence gate: which policy questions reach the model, and which go to a person.

The reranker scores each test question against every passage of each store's policy.
A question whose best score is below `MIN_SCORE` goes to a person. Good: questions the
policy does not answer. Bad: questions it answers, if the best passage was the right one.

It needs no database and no API key, only the reranker model on this computer:

    uv run python -m evals.check_gate
"""

import asyncio

from app.policy.files import POLICY_FOLDER, split_policy
from app.policy.reranker import MIN_SCORE, get_reranker
from evals.search_questions import questions_for

STORES = ("harbor", "pine")

# Questions neither policy answers. A person should take every one.
NOT_IN_POLICY = [
    "Do you sell bicycles?",
    "What is the capital of France?",
    "Can you write me a poem about the sea?",
    "Do you have a shop in Berlin I can visit?",
    "What are your opening hours?",
    "Is this jacket waterproof?",
    "Do you offer student discounts?",
    "Can I pay with crypto?",
    "Who is the CEO of your company?",
    "Do you ship to the moon?",
    "What size should I order, I'm 180cm?",
    "Are your products vegan?",
    "Do you have a loyalty programme?",
    "Can I buy in bulk for my business?",
    "Is the blender dishwasher safe?",
    "What is 17 times 23?",
    "Are you hiring?",
    "Can I book a personal shopper?",
    "How do I reset my password?",
    "Tell me a joke",
]


async def best(question: str, passages: list[tuple[str, str]]) -> tuple[float, str]:
    """The best score and the heading of the passage that got it."""
    scores = await get_reranker().score(question, [f"{h}\n{c}" for h, c in passages])
    top = max(range(len(scores)), key=scores.__getitem__)
    return scores[top], passages[top][0]


async def main() -> None:
    answered_right = answered_total = refused = refused_total = 0
    lost = []
    for store in STORES:
        passages = split_policy((POLICY_FOLDER / f"{store}.md").read_text(encoding="utf-8"))
        for question, right in questions_for(store):
            score, heading = await best(question, passages)
            if heading in right:
                answered_total += 1
                if score >= MIN_SCORE:
                    answered_right += 1
                else:
                    lost.append((score, store, question))
        for question in NOT_IN_POLICY:
            score, _ = await best(question, passages)
            refused_total += 1
            refused += score < MIN_SCORE

    print(f"Gate: a best score below {MIN_SCORE} goes to a person")
    print(f"Answerable, reaches the model: {answered_right} of {answered_total}")
    print(f"Not in the policy, goes to a person: {refused} of {refused_total}")
    for score, store, question in sorted(lost):
        print(f"  sent to a person although answerable ({store}, {score:.2f}): {question}")


if __name__ == "__main__":
    asyncio.run(main())

"""The fixed test conversations. The runner that scores the agents is build step 6."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, TypeAdapter

from app.db.models import Route


class Case(BaseModel):
    id: str
    store: str = "harbor"
    user: str
    message: str
    route: Route
    outcome: Literal["refunded", "needs_manager", "declined", "exchanged", "answered", "handed_off"]


def load_cases() -> list[Case]:
    return TypeAdapter(list[Case]).validate_json(
        Path(__file__).with_name("cases.json").read_text(encoding="utf-8")
    )

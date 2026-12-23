"""Router agent (build step 2).

To build: call `get_llm().parse(...)` with `RouteDecision` as the schema, then save the
route on the conversation. If the model fails, choose Route.HUMAN.
"""

from pydantic import BaseModel

from app.db.models import Route


class RouteDecision(BaseModel):
    route: Route

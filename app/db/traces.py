"""Print the newest reply traces of every store, newest first.

Run: uv run --env-file .env python -m app.db.traces
"""

import asyncio

from sqlalchemy import select

from app.db.models import ReplyTrace
from app.db.session import AdminSession, admin_engine

SHOWN = 20
ROW = "{:<20} {:>5} {:<13} {:>5} {:>7} {:>7} {:>9} {:>8}  {}"


async def main() -> None:
    async with AdminSession() as session:
        found = await session.scalars(
            select(ReplyTrace).order_by(ReplyTrace.created_at.desc()).limit(SHOWN)
        )
        traces = found.all()
    await admin_engine.dispose()
    if not traces:
        print("No traces yet. Send a chat message first.")
        return
    print(
        ROW.format(
            "time", "store", "route", "calls", "tok in", "tok out", "answer ms", "total ms", "error"
        )
    )
    for t in traces:
        print(
            ROW.format(
                f"{t.created_at.astimezone():%Y-%m-%d %H:%M:%S}",
                t.store_id,
                t.route or "-",
                t.model_calls,
                t.input_tokens,
                t.output_tokens,
                "-" if t.answer_ms is None else t.answer_ms,
                t.total_ms,
                t.error or "",
            )
        )


if __name__ == "__main__":
    asyncio.run(main())

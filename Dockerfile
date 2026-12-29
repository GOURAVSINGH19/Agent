# The API. The same image runs the admin commands and the mock store. See docs/DEPLOY.md.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY migrations migrations
COPY app app
COPY mock_store mock_store

RUN python -c "from app.policy.embeddings import LocalEmbedder; LocalEmbedder()._model"
RUN python -c "from app.policy.reranker import LocalReranker; LocalReranker()._model"

RUN useradd --create-home app && chown -R app models
USER app

ENV APP_ENV=prod
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

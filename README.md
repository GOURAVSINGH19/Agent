# Support Agent

A multi-store customer support agent for returns, exchanges, order tracking, and policy questions.

The system uses an LLM to understand requests and write replies, while Python policy code decides whether an action is allowed. Customers can resolve common cases in a React chat, and managers can approve refunds, answer waiting chats, and configure store rules.

> [!NOTE]
> This is a working demo backed by test stores and a mock storefront. Stripe is supported in test mode, but it is not connected to a real Shopify store yet.

## Features

- **Store-aware chat** - customer and manager flows are separated by signed-in store and role
- **Return planning** - collects the order, item, condition, and reason before applying policy
- **Exchange planning** - creates exchange requests and RMAs without issuing refunds
- **Order tracking** - looks up a customer's own order and reads shipping status
- **Policy search** - combines vector search, PostgreSQL full-text search, reciprocal-rank fusion, and a local reranker
- **Human handoff** - a request for a person, a very upset customer, a failed router, or a low-confidence policy answer sends the chat to the waiting-chat queue
- **Waiting chats** - managers reply to waiting customers, then close the chat or hand it back to the agent; customers see the store's real recent wait time
- **Manager approvals** - refunds at or above a store's automatic limit require a manager decision
- **Reply check** - code blocks any reply that claims an unpaid refund or an approval that was not given, and hands the chat to a person
- **Store settings** - managers change their store's return window, refund limit, and exchange rules, and invite other managers by email; a change that disagrees with the store's policy text is refused
- **Abuse limits** - per-person message limits, duplicate-message rejection, card-number masking before storage, and a monthly token limit per store
- **Streaming replies** - a fixed acknowledgement goes out first, then the API streams generated text to the web client
- **Refund retries** - a background job pays approved refunds that failed, with the same idempotency key
- **Ratings and metrics** - customers rate closed chats 1 to 5; a manager Numbers page shows automation rate, CSAT, response times, outcomes, and token use
- **Tracing and evals** - records latency, route, model, token use, outcome, and failures; scores routes, planning, search, outcomes, and reply quality
- **Row-level isolation** - application queries and PostgreSQL policies both enforce store ownership

## Technology

| Area | Technology |
|---|---|
| API | Python 3.12+, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL 17, pgvector |
| Models | Gemini or Groq, with local BGE embedding and reranker models |
| Authentication | Clerk |
| Frontend | React 19, TypeScript, Vite |
| Payments | Stripe test mode or mock-store payments |
| Packaging | `uv`, Docker, Docker Compose |
| Tests | pytest, Ruff |

## Architecture

```mermaid
flowchart LR
    Customer([Customer]) --> Web[React web app]
    Manager([Manager]) --> Web
    Web --> API[FastAPI API]
    API --> Auth[Clerk auth]
    API --> Router[Router agent]
    Router --> Returns[Return planner]
    Router --> Exchanges[Exchange planner]
    Router --> Status[Order status]
    Router --> QA[Q&A agent]
    QA --> Search[Hybrid policy search]
    Returns --> Rules[Python policy rules]
    Exchanges --> Rules
    Status --> Tools
    Rules --> Tools[Tools: built, on the mock store]
    Tools --> Store[Mock store / 3PL]
    Tools --> Stripe[Stripe test mode]
    API --> Postgres[(PostgreSQL + pgvector)]
```

The model selects a route and gathers user-facing details. Policy and ownership decisions are made in code before a refund or exchange can occur.

For component and security details, see the [high-level design](docs/HLD.md).

## Repository layout

| Path | Purpose |
|---|---|
| `app/api/` | Authentication, chat, orders, approvals, metrics, settings, and waiting chats |
| `app/agents/` | Router, Q&A, return, exchange, and reply handling |
| `app/tools/` | Store, shipping, return, exchange, and payment integrations |
| `app/policy/` | Store policy rules, embeddings, retrieval, reranking, and policy text |
| `app/db/` | SQLAlchemy models, sessions, seeds, and database utilities |
| `app/llm/` | Gemini and Groq clients behind a shared interface |
| `web/src/` | Customer chat and manager screens |
| `mock_store/` | Fake Shopify and shipping APIs with seeded test stores |
| `evals/` | Conversation cases and scoring checks |
| `tests/` | API and business-rule test suite |
| `migrations/` | Alembic database migrations |
| `docs/` | Architecture, deployment, evaluation, and implementation guide |

## Prerequisites

- [uv](https://docs.astral.sh/uv/)
- Python 3.12 or later
- Node.js 22 or later
- Docker Desktop or Docker Engine
- A PostgreSQL database for local development
- A [Clerk](https://clerk.com) application for sign-in
- A Gemini or Groq API key for live model replies

Neon is the documented hosted database, but any PostgreSQL database with pgvector and asyncpg support can be used.

## Quick start

The app uses a separate local Docker database for tests and an external database for normal API development.

### 1. Configure environment variables

Create `.env` in the repository root:

```dotenv
DATABASE_URL=postgresql://<user>:<password>@<host>/<database>?sslmode=require
DATABASE_ADMIN_URL=postgresql://<owner>:<password>@<host>/<database>?sslmode=require

CLERK_ISSUER=https://<your-clerk-domain>
CLERK_SECRET_KEY=<clerk-secret-key>
LLM_PROVIDER=gemini
GEMINI_API_KEY=<gemini-api-key>
```

See [Environment variables](#environment-variables) for the complete list.

Create `web/.env.local`:

```dotenv
VITE_CLERK_PUBLISHABLE_KEY=<clerk-publishable-key>
VITE_API_URL=http://127.0.0.1:8000
```

For Neon setup and production-style configuration, follow [docs/DEPLOY.md](docs/DEPLOY.md).

### 2. Install dependencies and initialize the database

```powershell
uv sync
npm --prefix web install

uv run --env-file .env alembic upgrade head
uv run --env-file .env python -m app.db.roles
uv run --env-file .env python -m app.db.seed
uv run --env-file .env python -m app.policy.index
```

`app.policy.index` validates that policy passage text agrees with each store's configured limits.

### 3. Create a local account

Create a manager:

```powershell
uv run --env-file .env python -m app.db.add_user `
  --store harbor `
  --email you@example.com `
  --name "Your Name" `
  --role manager
```

Create a customer with four demo orders:

```powershell
uv run --env-file .env python -m app.db.add_user `
  --store harbor `
  --email customer@example.com `
  --name "Demo Customer" `
  --role customer

uv run --env-file .env python -m app.db.add_demo_orders `
  --email customer@example.com
```

The email must match the email used to sign in through Clerk.

### 4. Start the services

Run each command in a separate terminal:

```powershell
# API
uv run --env-file .env uvicorn app.main:app --reload --reload-dir app --port 8000

# Mock Shopify and 3PL
uv run uvicorn mock_store.main:app --port 8001

# Web app
npm --prefix web run dev
```

Optionally, start the job that retries failed refunds every 5 minutes:

```powershell
uv run --env-file .env python -m app.tools.returns --every 5
```

Or run it in Docker with `docker compose --profile jobs up -d retry`. Without `--every`, the command runs once and exits.

Open `http://localhost:5173/?store=harbor`.

- API documentation: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`
- Mock store: `http://localhost:8001`

The seeded stores are:

| Store | Return window | Automatic refund limit |
|---|---:|---:|
| Harbor Goods | 30 days | $50 |
| Pine Outfitters | 14 days | $100 |

Refresh demo purchase dates at any time:

```powershell
uv run --env-file .env python -m app.db.seed
```

## Environment variables

Backend settings are read only from the process environment. `.env` files are supported through tools such as `uv run --env-file .env`; the application itself does not load them.

| Variable | Purpose | Default |
|---|---|---|
| `DATABASE_URL` | Runtime PostgreSQL connection, using the restricted `support_app` role | required |
| `DATABASE_ADMIN_URL` | Migrations and administrative seed commands | none |
| `CLERK_ISSUER` | Clerk Frontend API URL | none |
| `CLERK_SECRET_KEY` | Clerk server-side secret | none |
| `LLM_PROVIDER` | `gemini` or `groq` | `gemini` |
| `GEMINI_API_KEY` | Gemini API key | none |
| `GEMINI_MODEL` | Gemini model name | `gemini-3.5-flash-lite` |
| `GROQ_API_KEY` | Groq API key | none |
| `LLM_MODEL` | Groq model name | `openai/gpt-oss-120b` |
| `JUDGE_MODEL` | Groq model used by the eval judge | `openai/gpt-oss-120b` |
| `MESSAGES_PER_MINUTE` | Customer message limit across chats | `10` |
| `MESSAGES_PER_HOUR` | Customer message limit across chats | `100` |
| `PAYMENTS` | `mock` or `stripe` | `mock` |
| `STRIPE_SECRET_KEY` | Stripe test secret key; live keys are rejected | none |
| `MOCK_STORE_URL` | Mock store or 3PL base URL | `http://127.0.0.1:8001` |
| `WEB_ORIGIN` | Allowed frontend origin | `http://localhost:5173` |
| `APP_ENV` | `dev`, `test`, or `prod` | `dev` |

Frontend variables:

| Variable | Purpose | Default |
|---|---|---|
| `VITE_API_URL` | FastAPI base URL | `http://127.0.0.1:8000` |
| `VITE_CLERK_PUBLISHABLE_KEY` | Clerk browser publishable key | required |

## Tests and checks

Start the local PostgreSQL test database:

```powershell
docker compose up -d --wait
```

Run the test suite and linters:

```powershell
uv run pytest
uv run ruff check .
npm --prefix web run build
npm --prefix web run lint
```

Tests create their own `support_test` database and do not modify Neon or require provider API keys. GitHub Actions runs the same checks on pushes to `main` and on pull requests.

For the full model evaluation suite:

```powershell
uv run --env-file .env python -m evals.check_all
```

The suite checks routes, planning, policy search, outcomes, and replies. It makes real model requests and requires the configured provider and judge keys.

Useful focused checks:

```powershell
uv run --env-file .env python -m evals.check_search
uv run --env-file .env python -m evals.check_outcomes
uv run python -m evals.check_gate
uv run python -m evals.check_judge
```

## Policy search

Policy search uses two independent retrieval methods:

1. A local `bge-small-en-v1.5` embedding search against `pgvector`
2. PostgreSQL full-text search over a generated `tsvector`

Reciprocal-rank fusion merges both result sets. The local `bge-reranker-base` cross-encoder then reranks the top passages.

If the router identifies a policy question and the reranker falls below the configured confidence threshold, the message is handed to a person instead of allowing the model to answer.

## Traces

Every completed reply can add a row to `reply_traces` containing:

- Route, provider model, and number of model calls
- Input and output token counts
- First-text, answer, and total timing
- Outcome, such as `refunded` or `declined`, and the tools used
- Error or failure state

Chat text is not stored in the trace.

View recent traces:

```powershell
uv run --env-file .env python -m app.db.traces
```

## Deployment

The API includes a Dockerfile and `/health` endpoint. The web app is a static Vite build.

The documented deployment flow uses:

- Neon for PostgreSQL
- Clerk for sign-in
- a container host for the API
- Stripe test mode for refunds
- a separate private mock-store service
- a static host for `web`

See [Deployment guide](docs/DEPLOY.md) for database roles, migrations, environment variables, and service commands.

## Security and isolation

- The store comes from the signed-in user, never from a request or model output.
- Every owned query filters by store and user.
- PostgreSQL foreign keys and row-level security prevent mixed-store rows and access.
- Policy rules are plain Python and are tested independently of prompts.
- Every refund uses an idempotency key so retries cannot pay twice.
- Tool calls load an owned order before changing a return or exchange.
- Customer messages are untrusted; prompt-injection eval cases must not bypass refund rules.

## Documentation

- [High-level design](docs/HLD.md)
- [Deployment guide](docs/DEPLOY.md)
- [Evaluation design](docs/EVALS_HLD.md)

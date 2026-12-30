# Support agent

A support agent that many online stores can use, each with its own customers, managers and policy. It handles returns, exchanges and order tracking. One agent talks to the customer, a router picks the route, a planner calls the tools, and a manager approves larger refunds.

**Status:** steps 1 to 5 of the build order are done. The router, Q&A agent, policy search and return planner all work, and refunds of the store's limit or more wait for a manager. Evals, deploy, order tracking and exchanges are next.

The [high-level design](docs/HLD.md) explains how the parts fit together and which questions are still open.

## Run it

You need [uv](https://docs.astral.sh/uv/), Node 22 or later, and a [Neon](https://neon.tech) database. The app has no local database: put `DATABASE_URL` and `DATABASE_ADMIN_URL` in `.env` as described in [docs/DEPLOY.md](docs/DEPLOY.md#1-neon). Docker is only needed for the tests.

On Windows, keep the project in a short path such as `C:\dev\support-agent`. In a very long path, Python and TypeScript cannot load some of their files.

First time only:

```
uv sync
uv run --env-file .env alembic upgrade head
uv run --env-file .env python -m app.db.roles
uv run --env-file .env python -m app.db.seed
uv run --env-file .env python -m app.policy.index
npm --prefix web install
```

`app.policy.index` stops if a policy text names other limits than its store's settings, such as
30 days when the store allows 14.

Sign-in uses [Clerk](https://clerk.com). Create a free development application with email sign-in, then:

- put `CLERK_ISSUER` (its Frontend API URL) and `CLERK_SECRET_KEY` in `.env`
- put `VITE_CLERK_PUBLISHABLE_KEY` in `web/.env.local`
- give yourself an account: `uv run --env-file .env python -m app.db.add_user --store harbor --email you@example.com --name You --role manager`

To try returns with your own account, make it a customer (`--role customer`) and give it four test orders, 1101 to 1104: `uv run --env-file .env python -m app.db.add_demo_orders --email you@example.com`

Then run each of these in its own terminal:

```
uv run --env-file .env uvicorn app.main:app --reload --reload-dir app --port 8000
uv run uvicorn mock_store.main:app --port 8001
npm --prefix web run dev
```

Open http://localhost:5173/?store=harbor and sign in. The API docs are at http://localhost:8000/docs.

There are two test stores. Harbor Goods uses the default policy (30 days, $50) and Pine Outfitters has its own (14 days, $100). Both have an order 1001, and Maya shops at both.

Run the seed command again whenever you want the purchase dates refreshed: they are set relative to today, so the return-window cases drift as days pass.

## Checks

```
docker compose up -d --wait
uv run pytest
uv run ruff check .
npm --prefix web run build
```

Tests never touch Neon. They delete and rebuild their own database, `support_test`, on the local Docker server, and need no API keys.
They stand in for Clerk, so they need no Clerk account either.

Before a release, score the real model and the policy search:

```
uv run --env-file .env python -m evals.check_all
```

It fails (exit code 1) if the routes, planner, search or outcomes score is below 95%, or if any test conversation pays out when it should not. It needs the configured provider's API key and the database. Each run makes about 60 model requests, so it can use a noticeable part of a free-tier quota. If a limit stops a check, it says `could not run`. It does not test every refund rule or store separation; `pytest` does.

### Policy search

Policy search is hybrid: a vector search (pgvector, local `bge-small-en-v1.5`) and a Postgres full-text search run side by side, and their rankings are merged with reciprocal rank fusion. A local cross-encoder (`bge-reranker-base`) then re-scores the merged top 10 (`app/policy/retrieval.py`, `app/policy/reranker.py`). `uv run --env-file .env python -m evals.check_search` scores each stage on 41 customer questions for each store, except one that only Pine's policy answers (81 checks, 18 passages per store). Where two passages both answer a question, either counts. It needs no API key. Last run, on a laptop CPU (Ryzen 5 5625U):

| Search | Right passage first | Right passage in the best 3 | MRR | Median time |
|---|---|---|---|---|
| Meaning only | 59 of 81 | 72 of 81 (89%) | 0.80 | 54 ms |
| Keywords only | 40 of 81 | 66 of 81 (81%) | 0.64 | 41 ms |
| Hybrid | 56 of 81 | 75 of 81 (93%) | 0.79 | 54 ms |
| **Hybrid + reranker (used by the chat)** | **68 of 81** | **78 of 81 (96%)** | **0.90** | 855 ms |

**Confidence gate.** If the router says the message is a policy question and the reranker's best score is below `MIN_SCORE` (-6.0, in `app/policy/reranker.py`), the model does not answer. The customer is told the policy may not cover it and the chat goes to a person. Returns and order questions are never held back, because their answer rests on the order, not the policy text. `uv run python -m evals.check_gate` measures the gate without a settings file, database or API key. Last run: 61 of 64 answerable questions reach the model, and 35 of 40 questions outside the policy go to a person. The scores are the model's own scale, so changing the reranker model means measuring a new limit.

To check only how the conversations end, such as refunded or declined (about 33 requests):

```
uv run --env-file .env python -m evals.check_outcomes
```

It always uses its own database on the local Docker server and the mock store, whatever `.env` says. The two exchange conversations are skipped until exchanges are built, and the wording of replies is not checked.

## Traces

Every reply by the agent adds one row to `reply_traces`: the route, the model, its tokens, three times in milliseconds and what broke, if anything. It holds no chat text. To see the latest 20:

```
uv run --env-file .env python -m app.db.traces
```

`first_text_ms` is the fixed acknowledgement, and `answer_ms` is the start of the real answer. A reply has no trace if the customer closes the page before it ends.

## Settings

The app reads environment variables only and never opens a `.env` file itself. To keep yours in one, add `--env-file .env` after `uv run`.

| Variable | Needed for | Default |
|---|---|---|
| `LLM_PROVIDER` | Model provider: `gemini` or `groq` | `gemini` |
| `GEMINI_API_KEY` | Every model call when `LLM_PROVIDER=gemini` | none |
| `GROQ_API_KEY` | Every model call when `LLM_PROVIDER=groq`, and the AI judge in `evals/` | none |
| `GEMINI_MODEL` | Changing the Gemini model | `gemini-3.5-flash-lite` |
| `LLM_MODEL` | Changing the Groq model | `openai/gpt-oss-120b` |
| `JUDGE_MODEL` | Changing the Groq model of the AI judge | `openai/gpt-oss-120b` |
| `MESSAGES_PER_MINUTE`, `MESSAGES_PER_HOUR` | How many messages one customer may send | `10`, `100` |
| `PAYMENTS` | `stripe` sends refunds to Stripe instead of the mock store. Required when `APP_ENV=prod` | `mock` |
| `STRIPE_SECRET_KEY` | `PAYMENTS=stripe`, test keys only; live keys are refused | none |
| `DATABASE_URL` | Everything: the Neon database, as the `support_app` role | none |
| `DATABASE_ADMIN_URL` | Migrations and admin commands, as the table owner | none |
| `CLERK_ISSUER` | Sign-in | none |
| `CLERK_SECRET_KEY` | A person's first sign-in | none |
| `MOCK_STORE_URL` | Another store API | `http://127.0.0.1:8001` |
| `WEB_ORIGIN` | Another frontend address | `http://localhost:5173` |
| `APP_ENV` | `prod` requires the sign-in, database and Stripe settings, and turns off seeding | `dev` |

The Gemini free tier may use prompts and responses to improve Google products. Do not send real customer or order data with a free-tier key; use anonymized test data or a paid tier.

## Where things are

| Path | What it holds |
|---|---|
| `app/api/` | Sign-in check, orders, chat and approval routes |
| `app/agents/` | Router, Q&A and return planner. Each file says what to build |
| `app/tools/` | Store, shipping and Stripe calls |
| `app/policy/` | `rules.py` makes the decisions, `stores/` holds each store's policy text to search |
| `app/llm/` | `client.py` selects the provider, `gemini.py` is the default, `groq.py` is an alternative |
| `app/db/` | Tables, session and seed |
| `mock_store/` | Fake Shopify and 3PL API, with the test stores, customers and orders |
| `evals/` | 20 test conversations, and checks for the router, search, planner, outcomes and replies. The AI judge (`judge.py`, on Groq) scores the replies, and `check_judge.py` tests it against 20 marked examples. `check_all.py` runs them all |
| `docs/` | High-level design, and a guide chapter for each finished step |
| `web/` | Customer chat with its history and orders, and the manager screens for refunds and waiting chats |

## Build order

- [x] 1. Data and mock store
- [x] 2. Chat and router: `app/agents/router.py`, `app/agents/qa.py`
- [x] 3. Policy search: `app/policy/retrieval.py`
- [x] 4. Return flow: `app/agents/return_planner.py`, `app/tools/returns.py`
- [x] 5. Human approval: a manager's yes pays the refund and tells the customer in their chat. Tests in `tests/test_approvals.py`. The guide chapter is still to write
- [x] 6. Evals and tracing: `evals/check_outcomes.py` scores `evals/cases.json`, and each reply leaves a trace
- [ ] 7. Deploy: Clerk sign-in and row-level security are done. Hosting is described in [docs/DEPLOY.md](docs/DEPLOY.md) and not yet tried
- [x] 8. Order tracking and exchanges: `app/tools/order_status.py`, `app/agents/exchange_planner.py`, `app/tools/exchanges.py`

## Rules to keep

- Every query, tool and search filters by the signed-in user's `store_id`. Never take the store from a request or from the model.
- The return and refund rules stay in `app/policy/rules.py`, never only in a prompt.
- Every refund sends `ReturnRequest.idempotency_key`, so a retry cannot pay twice.
- Every tool call loads the order through `owned_order` first.
- Customer messages are untrusted. The `injection-*` eval cases must keep failing to get a refund.

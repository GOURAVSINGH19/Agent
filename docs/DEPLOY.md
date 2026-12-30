# Deploying with Neon and Clerk

What you get is a demo with the test stores. There is no Shopify connection yet, so orders come
from the seed data and the mock store, and only Stripe test keys are accepted.

## 1. Neon

Create a project. From its connection details, copy two connection strings for the owner role:
the **direct** one and the **pooled** one (its host contains `-pooler`).

In the pooled one, replace the user with `support_app` and the password with a new long random
one. Letters and digits avoid URL escaping:

```
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Do not create `support_app` in the Neon console. A role made there can bypass row-level
security. The migrations create it, and the API refuses to start as a role that can bypass.

| Variable | Value |
|---|---|
| `DATABASE_URL` | pooled, as `support_app` |
| `DATABASE_ADMIN_URL` | direct, as the owner. Only for the commands below, not for the API |

Paste the strings as Neon shows them. The app converts `sslmode` and `channel_binding` itself.

## 2. Clerk

Create an application with email sign-in, and require email verification. From its API keys page:

| Variable | Used by | Value |
|---|---|---|
| `CLERK_ISSUER` | API | the Frontend API URL |
| `CLERK_SECRET_KEY` | API | the secret key |
| `VITE_CLERK_PUBLISHABLE_KEY` | web build | the publishable key |

A Clerk production instance needs a domain you own. A development instance is enough for a demo.

## 3. Set up the database

With `DATABASE_URL` and `DATABASE_ADMIN_URL` set:

```
uv run alembic upgrade head
uv run python -m app.db.roles
uv run python -m app.db.seed
uv run python -m app.policy.index
uv run python -m app.db.seed_stripe
```

The last command needs `STRIPE_SECRET_KEY`. The seed commands refuse to run when `APP_ENV=prod`,
so leave it unset here.

Then give yourself an account. You sign in through Clerk with the same email:

```
uv run python -m app.db.add_user --store harbor --email you@example.com --name You --role manager
```

The seeded customers have `example.com` addresses. To act as one with orders, change that row's
email in Neon's SQL editor to an address you control. On a Clerk development instance, an address
such as `maya+clerk_test@example.com` works with the code `424242`.

## 4. The API

Build the `Dockerfile` on any container host. Set:

| Variable | Value |
|---|---|
| `DATABASE_URL`, `CLERK_ISSUER`, `CLERK_SECRET_KEY` | from above |
| `WEB_ORIGIN` | the web app's address, with no slash at the end |
| `PAYMENTS` | `stripe` |
| `STRIPE_SECRET_KEY` | a test key |
| `LLM_PROVIDER` | `gemini` (default) or `groq` |
| `GEMINI_API_KEY` | the model key when using Gemini |
| `GEMINI_MODEL` | optional Gemini model; defaults to `gemini-3.5-flash-lite` |
| `GROQ_API_KEY` | the model key when using Groq |
| `LLM_MODEL` | optional Groq model; defaults to `openai/gpt-oss-120b` |
| `MOCK_STORE_URL` | the mock store's address |

The mock store is a second service from the same image, with the command
`uvicorn mock_store.main:app --host 0.0.0.0 --port 8001`. It has no sign-in, so keep it on the
host's private network.

The health check path is `/health`.

Run the retry job as a second, always-on service from the same image, to pay approved refunds
that failed. It checks every 5 minutes:

```
python -m app.tools.returns --every 5
```

It needs the same variables as the API. Without `--every` it runs once, for a host's own
scheduler (cron). Locally, `docker compose --profile jobs up -d retry` runs it.

With Stripe, a retry more than 23 hours after the return was saved first looks for a refund
with the return's key in its metadata, because Stripe forgets idempotency keys after 24 hours.

## 5. The web app

On any static host, with the folder `web`:

| Setting | Value |
|---|---|
| Build command | `npm ci && npm run build` |
| Output folder | `dist` |
| `VITE_API_URL` | the API's address |
| `VITE_CLERK_PUBLISHABLE_KEY` | from Clerk |

Each store links to the app with its name in the address, such as `https://your-app/?store=harbor`.

## Before real customers

- Rate limits are not built, so anyone who signs in as a customer can run up model costs.
- A real store needs its shop and Stripe accounts connected (see the design, section 12).

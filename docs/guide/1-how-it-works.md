# Chapter 1: how the code works

This chapter explains the code that already exists, by following one customer from sign-in to sending a message. In [chapter 2](2-router-and-replies.md) you write the first AI agents yourself.

Keep the real files open next to this page. The pieces shown here are shortened.

## The big picture

```
Browser (web/)
   |  HTTP
   v
API (app/api/)  ------>  Agents (app/agents/)  ------>  Model (app/llm/)
   |                         |
   v                         v
Database (app/db/)       Policy rules (app/policy/)
```

Three ideas explain most of the design:

1. **The model talks, the code decides.** The model may explain a rule, but plain Python applies it.
2. **The store comes from the signed-in user.** It never comes from the request, so nobody can ask for another store's data.
3. **Each file has one job.** When something breaks, you know where to look.

## 1. Settings: `app/config.py`

```python
class Settings(BaseSettings):
    app_env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://support:support@127.0.0.1:5434/support"
```

`BaseSettings` reads environment variables. If `DATABASE_URL` is set, it replaces the default. `Literal` allows only the listed values, so a typo like `APP_ENV=production` stops the app at the start instead of causing a strange bug later.

`get_settings()` has `@lru_cache` above it. That means "run once, then return the same result", so the settings are read only one time.

## 2. Tables: `app/db/models.py`

Each class is a table, and each `Mapped[...]` line is a column:

```python
class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int]
    number: Mapped[str] = mapped_column(String(32))
```

There are two identifiers on purpose. `id` is ours and is unique everywhere. `number` is what the customer sees, and two stores can both have an order 1001.

The most important part is this link:

```python
def _same_store(column: str, parent: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["store_id", column], [f"{parent}.store_id", f"{parent}.id"])
```

A normal foreign key says "this order's user must exist". This one says "this order's user must exist **in the same store**". If our Python has a bug, the database still refuses to save a mixed row.

Money is stored in cents as a whole number: `price_cents = 2800` is $28.00. Decimal numbers like `0.1 + 0.2` are not exact in a computer, so they are never used for money.

## 3. Migrations: `migrations/`

Changing a class in `models.py` does not change the real database. A **migration** is a small script that does. Alembic compares your classes with the database and writes the script for you, and `alembic upgrade head` runs it. You will do this in chapter 2.

## 4. Talking to the database: `app/db/session.py`

```python
async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
```

A **session** is one conversation with the database. `yield` hands it to your route, and when the route is finished, Python comes back here and closes it.

You will see `async` and `await` everywhere. `await` means "this takes time, so let the server help someone else meanwhile". That matters here, because most of our time is spent waiting for the database or for the model.

## 5. Sign-in: `app/api/auth.py`

When you pick a test user, `dev_login` creates a **token**: a short text that holds the user's id and an end time, signed with our secret. The browser sends it with every request. Nobody can change the id inside without breaking the signature.

This function turns the token back into a user:

```python
async def current_user(
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
```

`Depends(...)` is how FastAPI gives a function what it needs. Any route that asks for `user: CurrentUser` gets a checked user. If the token is bad, the route never runs.

`current_manager` builds on it: it takes that user, checks the role, and returns error 403 for customers.

## 6. Ownership: `app/api/orders.py`

```python
    return await session.scalar(
        select(Order).where(
            Order.store_id == user.store_id, Order.user_id == user.id, Order.number == number
        )
    )
```

This is the rule from the start of the chapter, in code. Look at where each value comes from: the store and the user come from the token, and only `number` comes from the customer. For someone else's order, the answer is the same as for an order that does not exist, so nobody can find out which numbers are real.

## 7. Policy rules: `app/policy/rules.py`

```python
def refund_needs_manager(policy: StorePolicy, refund_cents: int) -> bool:
    if refund_cents <= 0:
        raise ValueError("A refund must be more than zero")
    return refund_cents >= policy.auto_refund_limit_cents
```

These functions do not touch the database, the network or the clock. Even the current time is passed in. The same input always gives the same answer, so they are easy to test and easy to trust.

## 8. Chat: `app/api/chat.py`

`send_message` checks that the chat belongs to the user, saves the message, then returns a `StreamingResponse`. The reply comes from a **generator**:

```python
    async for text in qa.reply(history):
        parts.append(text)
        yield text
```

A normal function returns once. A generator uses `yield` to hand over one piece, pause, and continue. Each piece goes to the browser at once, which is why text can appear word by word.

Today `qa.reply` only yields a fixed sentence. Chapter 2 replaces it.

## 9. The model: `app/llm/`

`client.py` describes what any model must be able to do:

```python
class LLM(Protocol):
    def stream_text(self, *, system: str, messages: list[ChatMessage]) -> AsyncIterator[str]:
```

A `Protocol` is a description, not working code. `gemini.py` and `groq.py` hold the real versions, and `get_llm()` picks one from the `LLM_PROVIDER` setting. The agents know only the description, which gives us two things: we can change provider in one file, and tests can use a fake model that is free and instant.

The two methods do different jobs:

- `stream_text` returns words for the customer.
- `parse` returns data in an exact shape, such as one of five routes. If the answer does not fit the shape, it raises an error.

## 10. The outside world: `app/tools/` and `mock_store/`

`mock_store` is a tiny separate server that pretends to be Shopify and a shipping company. `app/tools` calls it over HTTP, just as it will call the real ones.

Look at `create_authorization`. It sends an **idempotency key**. If the network fails and we send the same request again with the same key, the store returns the first result instead of creating a second return. Refunds use the same idea, so a retry cannot pay twice.

## Try it

Start the database and run the tests first. All of them should pass:

```powershell
docker compose up -d --wait
```

```powershell
uv run pytest -q
```

Now break something on purpose. This is the fastest way to understand what a line does. Undo each change afterwards.

1. In `app/api/orders.py`, remove `Order.user_id == user.id,` from `owned_order`. Run the tests. Which test fails, and what could a customer do now?
2. In `app/policy/rules.py`, change `>=` to `>` in `refund_needs_manager`. Which amount is now handled wrongly?
3. In `mock_store/data.py`, give Pine a different `return_window_days`. Which test notices?

To undo all changes to a file, for example the first one:

```powershell
git restore app/api/orders.py
```

Next: [chapter 2, the router and real replies](2-router-and-replies.md).

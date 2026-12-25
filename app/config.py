"""Settings come from environment variables only. See the table in README.md."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings
from sqlalchemy.engine import make_url

LOCAL_DATABASE_URL = "postgresql+asyncpg://support_app:support_app@127.0.0.1:5434/support"
LOCAL_ADMIN_URL = "postgresql+asyncpg://support:support@127.0.0.1:5434/support"


class Settings(BaseSettings):
    app_env: Literal["dev", "test", "prod"] = "dev"
    # The API connects as support_app, which row-level security applies to.
    database_url: str = LOCAL_DATABASE_URL
    # The owner of the tables. Only migrations and admin commands use it.
    database_admin_url: str = LOCAL_ADMIN_URL
    mock_store_url: str = "http://127.0.0.1:8001"
    web_origin: str = "http://localhost:5173"
    # Clerk's "Frontend API URL", such as https://your-app.clerk.accounts.dev
    clerk_issuer: str = ""
    clerk_secret_key: SecretStr | None = None
    llm_model: str = "openai/gpt-oss-120b"
    stripe_secret_key: SecretStr | None = None
    payments: Literal["mock", "stripe"] = "mock"

    @field_validator("database_url", "database_admin_url")
    @classmethod
    def for_asyncpg(cls, value: str) -> str:
        """Accept a connection string as Neon shows it, which is written for another driver."""
        url = make_url(value)
        query = dict(url.query)
        query.pop("channel_binding", None)
        if "sslmode" in query:
            query["ssl"] = query.pop("sslmode")
        url = url.set(drivername="postgresql+asyncpg", query=query)
        return url.render_as_string(hide_password=False)

    @field_validator("clerk_issuer")
    @classmethod
    def no_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @model_validator(mode="after")
    def complete_in_prod(self) -> "Settings":
        if self.app_env != "prod":
            return self
        if not self.clerk_issuer or self.clerk_secret_key is None:
            raise ValueError("Set CLERK_ISSUER and CLERK_SECRET_KEY when APP_ENV=prod")
        if self.database_url == LOCAL_DATABASE_URL:
            raise ValueError("Set DATABASE_URL when APP_ENV=prod")
        if self.payments == "mock":
            raise ValueError("Set PAYMENTS=stripe when APP_ENV=prod")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

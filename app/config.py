"""Settings come from environment variables only. See the table in README.md."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings

DEV_JWT_SECRET = "local-development-secret-not-for-production"


class Settings(BaseSettings):
    app_env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://support:support@127.0.0.1:5434/support"
    mock_store_url: str = "http://127.0.0.1:8001"
    web_origin: str = "http://localhost:5173"
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    llm_model: str = "openai/gpt-oss-120b"
    stripe_secret_key: SecretStr | None = None
    payments: Literal["mock", "stripe"] = "mock"

    @model_validator(mode="after")
    def no_dev_secret_in_prod(self) -> "Settings":
        if self.app_env == "prod" and self.jwt_secret.get_secret_value() == DEV_JWT_SECRET:
            raise ValueError("Set JWT_SECRET when APP_ENV=prod")
        if self.app_env == "prod" and self.payments == "mock":
            raise ValueError("Set PAYMENTS=stripe when APP_ENV=prod")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

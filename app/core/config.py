from functools import lru_cache

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="APP_",
        populate_by_name=True,
        extra="ignore",
    )

    app_name: str = "technical_challenge"
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/technical_challenge",
        validation_alias=AliasChoices("database_url", "DATABASE_URL", "APP_DATABASE_URL"),
    )
    external_api_base_url: str = "http://localhost:8001/v1"
    external_api_token: str | None = "demo-key-123"
    external_api_timeout_seconds: float = 10.0
    external_api_page_size: int = 50
    company_match_auto_threshold: float = 0.93
    company_match_review_threshold: float = 0.75
    llm_model_name: str = "gpt-5.4-mini"
    openai_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("openai_api_key", "OPENAI_API_KEY", "APP_OPENAI_API_KEY"),
    )
    llm_cache_ttl_seconds: int = 60 * 60 * 24

    @field_validator("llm_model_name", mode="before")
    @classmethod
    def normalize_llm_model_name(cls, value: str | None) -> str:
        if value is None:
            return "gpt-5.4-mini"
        normalized = value.strip()
        return normalized or "gpt-5.4-mini"

    @field_validator("openai_api_key", mode="before")
    @classmethod
    def normalize_openai_api_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None

        for prefix in ("OPENAI_API_KEY=", "APP_OPENAI_API_KEY=", "AI__OPENAI_API_KEY="):
            if normalized.startswith(prefix):
                normalized = normalized.removeprefix(prefix).strip()
                break

        return normalized or None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

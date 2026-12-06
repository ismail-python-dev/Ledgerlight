"""Application settings, read from environment variables (see .env.example)."""
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: str = "postgresql+psycopg://invoices:invoices@localhost:5432/invoices"
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "minioadmin"
    s3_secret_key: SecretStr = SecretStr("minioadmin")
    s3_bucket: str = "documents"

    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "nvidia/nemotron-3.5-super-vl:free"
    openrouter_api_key: SecretStr | None = None
    llm_mode: Literal["live", "record", "replay"] = "live"
    llm_timeout_s: int = 120
    llm_replay_dir: str = "fixtures/llm_replay"

    api_key: SecretStr
    cors_origins: str = "http://localhost:3000"

    max_upload_mb: int = 200
    max_pages: int = 2000
    max_request_mb: int = 500      # whole multipart upload request
    stale_minutes: int = 30        # queued/processing longer than this may be reprocessed
    embed_model: str = "BAAI/bge-small-en-v1.5"
    ocr_text_min_chars: int = 50
    review_confidence: float = 0.6


@lru_cache
def get_settings() -> Settings:
    return Settings()

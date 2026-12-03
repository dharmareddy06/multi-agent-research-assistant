from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = (
        "postgresql+psycopg://researchpilot:researchpilot@127.0.0.1:5433/researchpilot"
    )
    test_database_url: str = (
        "postgresql+psycopg://researchpilot:researchpilot@127.0.0.1:5433/researchpilot_test"
    )
    frontend_origin: str = "http://localhost:3000"
    # Set to true when the app is served over HTTPS.
    cookie_secure: bool = False
    # inline: the API runs research itself. worker: it queues jobs in Redis for app.worker.
    job_mode: Literal["inline", "worker"] = "inline"
    redis_url: str = ""
    worker_concurrency: int = Field(2, ge=1, le=20)
    # How often a run that stopped is continued automatically before it waits for you.
    max_resumes: int = Field(2, ge=0, le=20)
    search_cache_hours: float = Field(24, ge=0)
    log_level: str = "INFO"
    llm_provider: Literal["groq", "fake"] = "groq"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    groq_reasoning_effort: Literal["low", "medium", "high"] = "low"
    groq_tokens_per_minute: int = Field(8000, ge=1000)
    run_token_budget: int = Field(100_000, ge=1000)
    storage_dir: Path = ROOT / "storage"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L6-v2"
    tavily_api_key: SecretStr = SecretStr("")
    search_timeout_seconds: float = Field(60, gt=0)
    search_max_attempts: int = Field(3, ge=1, le=10)
    llm_timeout_seconds: float = Field(60, gt=0)
    llm_max_attempts: int = Field(3, ge=1, le=10)
    llm_max_output_tokens: int = Field(4096, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()

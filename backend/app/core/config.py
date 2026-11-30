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
    llm_provider: Literal["groq", "fake"] = "groq"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    groq_reasoning_effort: Literal["low", "medium", "high"] = "low"
    tavily_api_key: SecretStr = SecretStr("")
    search_timeout_seconds: float = Field(60, gt=0)
    search_max_attempts: int = Field(3, ge=1, le=10)
    llm_timeout_seconds: float = Field(60, gt=0)
    llm_max_attempts: int = Field(3, ge=1, le=10)
    llm_max_output_tokens: int = Field(4096, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()

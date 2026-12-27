"""Runtime configuration loaded from host os.environ first, with .env as optional fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent
BACKEND_ENV_PATH = BACKEND_DIR / ".env"
ROOT_ENV_PATH = ROOT_DIR / ".env"

DEPRECATED_MODELS = frozenset({"gemini-2.5-flash"})


class Settings(BaseSettings):
    """Application settings reading os.environ first, with optional .env fallback."""

    model_config = SettingsConfigDict(
        extra="ignore",
    )

    llm_provider: Literal["gemini", "groq"] = "gemini"
    review_mode: Literal["cross_model", "same_model"] = "cross_model"

    gemini_model: str = "gemini-helium"
    gemini_fallback_model: str = "gemini-3.8-flash"
    gemini_resilience_models: str = "gemini-3.1-flash-lite,gemini-3.6-flash"
    gemini_api_key: str = ""
    google_api_key: str = ""

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_resilience_models: str = "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b"

    # MongoDB Atlas AI (Voyage code embeddings) — accepts standard & user aliases
    voyage_api_key: str = ""
    mongoai_api_key: str = ""
    mongodbai: str = ""
    mongoapi: str = ""
    mongodb_ai_endpoint: str = ""
    endpoint: str = "ai.mongodb.com"
    voyage_model: str = "voyage-code-3"

    # MongoDB Atlas cluster URI — accepts MONGODB_URI or MONGODBCONNECTION
    mongodb_uri: str = ""
    mongodbconnection: str = ""
    mongodb_db_name: str = "sentinel_pr"

    github_token: str = ""

    max_diff_chars: int = 48000
    critic_confidence_threshold: int = 70
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("gemini_model", "gemini_fallback_model")
    @classmethod
    def reject_deprecated_models(cls, value: str) -> str:
        normalized = value.strip()
        if normalized.lower() in DEPRECATED_MODELS:
            raise ValueError(
                f"Deprecated model '{normalized}' is prohibited by AGENTS.md. "
                "Use 'gemini-helium' (default) or 'gemini-3.8-flash'."
            )
        return normalized or "gemini-helium"

    @model_validator(mode="after")
    def resolve_aliases(self) -> "Settings":
        if not self.gemini_api_key.strip() and self.google_api_key.strip():
            self.gemini_api_key = self.google_api_key.strip()

        if not self.voyage_api_key.strip():
            for alias in (self.mongodbai, self.mongoai_api_key, self.mongoapi):
                if alias.strip():
                    self.voyage_api_key = alias.strip()
                    break

        if not self.mongodb_ai_endpoint.strip() and self.endpoint.strip():
            self.mongodb_ai_endpoint = self.endpoint.strip()

        if not self.mongodb_uri.strip() and self.mongodbconnection.strip():
            self.mongodb_uri = self.mongodbconnection.strip()

        return self

    @property
    def normalized_mongo_ai_url(self) -> str:
        raw = (self.mongodb_ai_endpoint or "ai.mongodb.com").strip().rstrip("/")
        if not raw.startswith(("http://", "https://")):
            raw = f"https://{raw}"
        if raw.endswith("/v1/embeddings"):
            return raw
        if raw.endswith("/v1"):
            return f"{raw}/embeddings"
        return f"{raw}/v1/embeddings"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def has_mongo_ai_key(self) -> bool:
        return bool(self.voyage_api_key.strip())

    @property
    def has_mongodb_uri(self) -> bool:
        return bool(self.mongodb_uri.strip())

    @property
    def has_github_token(self) -> bool:
        return bool(self.github_token.strip())

    def has_any_llm_key(self) -> bool:
        return bool(self.gemini_api_key.strip() or self.groq_api_key.strip())


def get_settings() -> Settings:
    """
    Load settings directly from host os.environ first; optional .env files only fill
    unset variables via load_dotenv(override=False).
    """
    if BACKEND_ENV_PATH.exists():
        load_dotenv(BACKEND_ENV_PATH, override=False)
    if ROOT_ENV_PATH.exists():
        load_dotenv(ROOT_ENV_PATH, override=False)
    return Settings()

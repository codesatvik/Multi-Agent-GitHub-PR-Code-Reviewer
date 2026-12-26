"""Runtime configuration loaded from host os.environ first, with .env as optional fallback."""

from __future__ import annotations

import os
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
    gemini_model: str = "gemini-helium"
    gemini_fallback_model: str = "gemini-3.8-flash"
    gemini_resilience_models: str = "gemini-3.1-flash-lite,gemini-3.6-flash"
    gemini_api_key: str = ""
    google_api_key: str = ""

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_resilience_models: str = "openai/gpt-oss-120b,qwen/qwen3.8-27b"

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
    def resolve_gemini_key_alias(self) -> "Settings":
        if not self.gemini_api_key.strip() and self.google_api_key.strip():
            self.gemini_api_key = self.google_api_key.strip()
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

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

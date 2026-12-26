"""LLM provider factory with strict Pydantic v2 structured outputs and automatic fallback."""

from __future__ import annotations

import logging
import os
import time
from typing import TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import BaseModel

from config import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# In-memory circuit breaker (seconds) for models returning 503/504/429/404 spikes
_MODEL_COOLDOWN_SECONDS = 300.0
_MODEL_COOLDOWN_UNTIL: dict[tuple[str, str], float] = {}


class LLMInvocationError(Exception):
    """Raised when all configured LLM providers/models fail."""


def _build_candidate_chain(settings: Settings) -> list[tuple[str, str]]:
    """Build ordered (provider, model) fallback chain respecting AGENTS.md invariants."""
    candidates: list[tuple[str, str]] = []

    def add_unique(provider: str, model: str) -> None:
        pair = (provider, model.strip())
        if pair[1] and pair not in candidates:
            candidates.append(pair)

    def add_gemini_chain() -> None:
        if not settings.gemini_api_key.strip():
            return
        add_unique("gemini", settings.gemini_model)
        add_unique("gemini", settings.gemini_fallback_model)
        for extra in settings.gemini_resilience_models.split(","):
            cleaned = extra.strip()
            if cleaned and cleaned.lower() != "gemini-2.5-flash":
                add_unique("gemini", cleaned)

    def add_groq_chain() -> None:
        if not settings.groq_api_key.strip():
            return
        add_unique("groq", settings.groq_model)
        for extra in settings.groq_resilience_models.split(","):
            cleaned = extra.strip()
            if cleaned:
                add_unique("groq", cleaned)

    if settings.llm_provider == "groq":
        add_groq_chain()
        add_gemini_chain()
    else:
        add_gemini_chain()
        add_groq_chain()

    return candidates


def _instantiate_chat_model(provider: str, model_name: str, settings: Settings):
    if provider == "gemini":
        os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "false")
        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=settings.gemini_api_key.strip(),
            temperature=0,
            max_retries=0,
            timeout=15,
        )
    if provider == "groq":
        return ChatGroq(
            model=model_name,
            api_key=settings.groq_api_key.strip(),
            temperature=0,
            max_retries=0,
            timeout=15,
        )
    raise ValueError(f"Unsupported LLM provider: {provider}")


def _coerce_schema(result: object, schema: type[T]) -> T:
    if isinstance(result, schema):
        return result
    if isinstance(result, BaseModel):
        return schema.model_validate(result.model_dump())
    if isinstance(result, dict):
        return schema.model_validate(result)
    raise ValueError(f"Unexpected structured output type: {type(result).__name__}")


async def invoke_structured(
    schema: type[T],
    system_prompt: str,
    user_prompt: str,
    settings: Settings | None = None,
) -> tuple[T, str]:
    """
    Invoke the configured LLM chain and return a strictly validated Pydantic v2 object
    along with the provider:model label that succeeded.
    """
    cfg = settings or get_settings()
    candidates = _build_candidate_chain(cfg)
    if not candidates:
        raise LLMInvocationError(
            "No LLM API key configured. Set GEMINI_API_KEY (or GROQ_API_KEY) in backend/.env."
        )

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]

    attempt_errors: list[str] = []
    now = time.monotonic()

    ordered_candidates = [
        c for c in candidates if _MODEL_COOLDOWN_UNTIL.get(c, 0.0) <= now
    ] + [
        c for c in candidates if _MODEL_COOLDOWN_UNTIL.get(c, 0.0) > now
    ]

    for provider, model_name in ordered_candidates:
        label = f"{provider}:{model_name}"
        methods = (
            ("json_schema", "function_calling")
            if provider == "gemini"
            else ("function_calling", "json_mode")
        )
        llm = _instantiate_chat_model(provider, model_name, cfg)

        for method in methods:
            try:
                structured = llm.with_structured_output(schema, method=method)
                raw_result = await structured.ainvoke(messages)
                parsed = _coerce_schema(raw_result, schema)
                _MODEL_COOLDOWN_UNTIL.pop((provider, model_name), None)
                return parsed, label
            except Exception as exc:
                err_msg = f"{label} ({method}): {type(exc).__name__}: {exc}"
                logger.warning("LLM structured call failed — %s", err_msg)
                attempt_errors.append(err_msg)
                lower_err = f"{type(exc).__name__} {exc}".lower()
                if any(
                    token in lower_err
                    for token in (
                        "503",
                        "504",
                        "429",
                        "unavailable",
                        "deadline",
                        "timeout",
                        "overloaded",
                        "high demand",
                        "quota",
                    )
                ):
                    _MODEL_COOLDOWN_UNTIL[(provider, model_name)] = (
                        time.monotonic() + _MODEL_COOLDOWN_SECONDS
                    )
                    break
                if any(
                    token in lower_err
                    for token in ("not found", "model_not_found", "404", "401", "403", "api key", "permission")
                ):
                    _MODEL_COOLDOWN_UNTIL[(provider, model_name)] = (
                        time.monotonic() + _MODEL_COOLDOWN_SECONDS
                    )
                    break

    summary = "; ".join(attempt_errors[:3])
    raise LLMInvocationError(f"All configured LLM attempts failed: {summary}")

"""Cross-model LLM router with strict Pydantic v2 structured outputs, token/cost telemetry, and circuit-breaker failover."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
import time
from typing import Generic, Literal, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import BaseModel

from config import Settings, get_settings
from schemas import ReviewMode

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
AgentRole = Literal["specialist", "critic"]

# In-memory circuit breaker (seconds) for models returning 429/503/504/404 spikes
_MODEL_COOLDOWN_SECONDS = 300.0
_MODEL_COOLDOWN_UNTIL: dict[tuple[str, str], float] = {}

# Approximate per-1M-token USD pricing for transparent cost telemetry
_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-helium": (0.15, 0.60),
    "gemini-3.8-flash": (0.15, 0.60),
    "gemini-3.6-flash": (0.12, 0.45),
    "gemini-3.1-flash-lite": (0.075, 0.30),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.08, 0.30),
    "qwen/qwen3.8-27b": (0.20, 0.60),
    "llama-3.3-70b-versatile": (0.59, 0.79),
}


@dataclass(frozen=True)
class LLMCallResult(Generic[T]):
    parsed: T
    model_label: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0


class LLMInvocationError(Exception):
    """Raised when all configured LLM providers/models fail."""


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> float:
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(model_name, (0.15, 0.60))
    cost = (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate
    return round(cost, 6)


def _extract_token_usage(raw_message: object) -> tuple[int, int]:
    """Extract (input_tokens, output_tokens) from LangChain AIMessage usage metadata."""
    if raw_message is None:
        return 0, 0
    usage = getattr(raw_message, "usage_metadata", None)
    if isinstance(usage, dict):
        return (
            int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0),
            int(usage.get("output_tokens") or usage.get("completion_tokens") or 0),
        )
    resp_meta = getattr(raw_message, "response_metadata", None)
    if isinstance(resp_meta, dict):
        token_usage = resp_meta.get("token_usage") or resp_meta.get("usage_metadata") or {}
        if isinstance(token_usage, dict):
            return (
                int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0),
                int(token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0),
            )
    return 0, 0


def build_candidate_chain(
    settings: Settings,
    role: AgentRole = "specialist",
    review_mode: ReviewMode | None = None,
) -> list[tuple[str, str]]:
    """
    Build ordered (provider, model) chain respecting AGENTS.md and cross-model routing.

    In `cross_model` mode (when both Gemini and Groq keys exist):
    - `specialist` agents route Groq-first (`openai/gpt-oss-120b` -> `qwen/qwen3.8-27b` -> `GROQ_MODEL`) then Gemini failover.
    - `critic` routes Gemini-first (`gemini-helium` -> `gemini-3.8-flash` -> resilience) then Groq failover.
    This eliminates same-model confirmation bias between specialists and the Adversarial Critic.
    """
    mode = review_mode or settings.review_mode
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

    def add_groq_chain(prefer_resilience_first: bool = False) -> None:
        if not settings.groq_api_key.strip():
            return
        resilience = [x.strip() for x in settings.groq_resilience_models.split(",") if x.strip()]
        if prefer_resilience_first:
            for extra in resilience:
                add_unique("groq", extra)
            add_unique("groq", settings.groq_model)
        else:
            add_unique("groq", settings.groq_model)
            for extra in resilience:
                add_unique("groq", extra)

    both_keys = bool(settings.gemini_api_key.strip() and settings.groq_api_key.strip())

    if mode == "cross_model" and both_keys:
        if role == "specialist":
            # Groq specialists -> Gemini fallback (cross-model vs Gemini Critic)
            add_groq_chain(prefer_resilience_first=True)
            add_gemini_chain()
        else:
            # Gemini Critic -> Groq fallback
            add_gemini_chain()
            add_groq_chain(prefer_resilience_first=True)
    elif settings.llm_provider == "groq":
        add_groq_chain(prefer_resilience_first=False)
        add_gemini_chain()
    else:
        add_gemini_chain()
        add_groq_chain(prefer_resilience_first=True)

    return candidates


def _instantiate_chat_model(provider: str, model_name: str, settings: Settings):
    if provider == "gemini":
        os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "false")
        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=settings.gemini_api_key.strip(),
            temperature=0,
            max_retries=0,
            timeout=18,
        )
    if provider == "groq":
        return ChatGroq(
            model=model_name,
            api_key=settings.groq_api_key.strip(),
            temperature=0,
            max_tokens=750,
            max_retries=0,
            timeout=18,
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


def _build_json_mode_messages(
    schema: type[T],
    system_prompt: str,
    user_prompt: str,
) -> list[SystemMessage | HumanMessage]:
    """Ensure explicit JSON schema instructions so Groq json_mode always returns valid Pydantic JSON."""
    compact_schema = json.dumps(schema.model_json_schema(), separators=(",", ":"))
    json_guard = (
        f"{system_prompt}\n\n"
        "OUTPUT FORMAT: Respond strictly with a single valid JSON object conforming to this JSON Schema "
        "(no markdown fences, no commentary outside JSON):\n"
        f"{compact_schema}"
    )
    return [SystemMessage(content=json_guard), HumanMessage(content=user_prompt)]


async def invoke_structured(
    schema: type[T],
    system_prompt: str,
    user_prompt: str,
    settings: Settings | None = None,
    role: AgentRole = "specialist",
    review_mode: ReviewMode | None = None,
) -> LLMCallResult[T]:
    """
    Invoke the role-routed LLM chain and return a strictly validated Pydantic v2 object
    with provider:model label and real token/cost telemetry.
    """
    cfg = settings or get_settings()
    candidates = build_candidate_chain(cfg, role=role, review_mode=review_mode)
    if not candidates:
        raise LLMInvocationError(
            "No LLM API key configured. Set GEMINI_API_KEY (or GROQ_API_KEY) in environment or backend/.env."
        )

    base_messages = [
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
            else ("json_mode", "function_calling")
        )
        llm = _instantiate_chat_model(provider, model_name, cfg)

        for method in methods:
            try:
                call_messages = (
                    _build_json_mode_messages(schema, system_prompt, user_prompt)
                    if method == "json_mode"
                    else base_messages
                )
                structured = llm.with_structured_output(
                    schema,
                    method=method,
                    include_raw=True,
                )
                envelope = await structured.ainvoke(call_messages)
                if isinstance(envelope, dict) and "parsed" in envelope:
                    if envelope.get("parsing_error") is not None and envelope.get("parsed") is None:
                        raise ValueError(f"Parsing error: {envelope['parsing_error']}")
                    parsed = _coerce_schema(envelope["parsed"], schema)
                    in_tok, out_tok = _extract_token_usage(envelope.get("raw"))
                else:
                    parsed = _coerce_schema(envelope, schema)
                    in_tok, out_tok = 0, 0

                _MODEL_COOLDOWN_UNTIL.pop((provider, model_name), None)
                return LLMCallResult(
                    parsed=parsed,
                    model_label=label,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    estimated_cost_usd=estimate_cost_usd(model_name, in_tok, out_tok),
                )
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
                        "rate_limit",
                    )
                ):
                    # Short 20s cooldown for per-minute TPM bursts, 300s for daily quota exhaustion
                    cooldown = (
                        300.0
                        if ("per day" in lower_err or "resource_exhausted" in lower_err)
                        else 20.0
                    )
                    _MODEL_COOLDOWN_UNTIL[(provider, model_name)] = (
                        time.monotonic() + cooldown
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

"""Code embeddings via MongoDB Atlas AI (voyage-code-3) with Gemini & deterministic local fallbacks."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from typing import Literal

import httpx

from config import Settings, get_settings

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


def _deterministic_local_embedding(text: str, dim: int = 128) -> list[float]:
    """Deterministic hashed token+trigram vector fallback for offline tests / degraded networks."""
    vec = [0.0] * dim
    tokens = _TOKEN_RE.findall(text.lower())
    features = list(tokens)
    for tok in tokens:
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append(tok[i : i + 3])
    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
        idx = int.from_bytes(digest, "big") % dim
        vec[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


async def embed_texts(
    texts: list[str],
    input_type: Literal["document", "query"] = "document",
    settings: Settings | None = None,
) -> tuple[list[list[float]], str]:
    """
    Embed texts using MongoDB Atlas AI (`voyage-code-3` at `https://ai.mongodb.com/v1/embeddings`).
    Falls back cleanly to Gemini `gemini-embedding-2` or deterministic local vectors on failure.
    """
    if not texts:
        return [], "none"

    cfg = settings or get_settings()

    # 1. Primary: MongoDB Atlas AI / Voyage Code Embeddings
    if cfg.has_mongo_ai_key:
        url = cfg.normalized_mongo_ai_url
        headers = {
            "Authorization": f"Bearer {cfg.voyage_api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload = {
            "input": texts,
            "model": cfg.voyage_model,
            "input_type": input_type,
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                body = resp.json()
                data = body.get("data") or []
                vectors = [item["embedding"] for item in sorted(data, key=lambda x: x.get("index", 0))]
                if len(vectors) == len(texts):
                    return vectors, f"mongodb-ai:{cfg.voyage_model}"
            else:
                logger.warning(
                    "MongoDB Atlas AI embeddings returned HTTP %s: %s",
                    resp.status_code,
                    resp.text[:200],
                )
        except Exception as exc:
            logger.warning("MongoDB Atlas AI embedding call failed: %s", exc)

    # 2. Secondary fallback: Gemini embedding API
    if cfg.gemini_api_key.strip():
        try:
            from google import genai  # type: ignore[import-untyped]

            client = genai.Client(api_key=cfg.gemini_api_key.strip())
            result = client.models.embed_content(
                model="gemini-embedding-2",
                contents=texts,
            )
            embs = [list(e.values) for e in (result.embeddings or [])]
            if len(embs) == len(texts):
                return embs, "gemini:gemini-embedding-2"
        except Exception as exc:
            logger.warning("Gemini embedding fallback failed: %s", exc)

    # 3. Deterministic offline fallback
    return [_deterministic_local_embedding(t) for t in texts], "local:hash-trigram"

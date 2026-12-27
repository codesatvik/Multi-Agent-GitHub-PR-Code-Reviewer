"""MongoDB Atlas persistence and semantic vector memory for reviews & dismissed false positives."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Literal
import uuid

from pymongo import DESCENDING, MongoClient

from config import BACKEND_DIR, Settings, get_settings
from embeddings import cosine_similarity, embed_texts
from schemas import (
    EvaluatedFinding,
    FeedbackResponse,
    Finding,
    MemoryHit,
    ReviewReport,
    ReviewSummaryItem,
)

logger = logging.getLogger(__name__)

LOCAL_MEMORY_FILE = BACKEND_DIR / ".local_memory.json"
VECTOR_INDEX_NAME = "dismissed_vector_index"


class MemoryStore:
    """
    Persists PR reviews, developer feedback, and embedded dismissed false-positive patterns
    in MongoDB Atlas (with automatic local JSON fallback if Atlas is unconfigured/unreachable).
    """

    def __init__(self, local_path: Path | None = None) -> None:
        self._client: MongoClient | None = None
        self._client_uri: str = ""
        self._db_name: str = "sentinel_pr"
        self._local_path = local_path or LOCAL_MEMORY_FILE

    def _get_db(self, settings: Settings | None = None):
        cfg = settings or get_settings()
        uri = cfg.mongodb_uri.strip()
        if not uri:
            return None
        if self._client is None or self._client_uri != uri:
            self._client = MongoClient(
                uri,
                serverSelectionTimeoutMS=5000,
                connectTimeoutMS=5000,
                socketTimeoutMS=10000,
            )
            self._client_uri = uri
            self._db_name = cfg.mongodb_db_name
        return self._client[self._db_name]

    def _load_local(self) -> dict[str, list[dict[str, Any]]]:
        if not self._local_path.exists():
            return {"reviews": [], "dismissed_patterns": [], "feedback": []}
        try:
            data = json.loads(self._local_path.read_text(encoding="utf-8"))
            return {
                "reviews": list(data.get("reviews") or []),
                "dismissed_patterns": list(data.get("dismissed_patterns") or []),
                "feedback": list(data.get("feedback") or []),
            }
        except Exception:
            return {"reviews": [], "dismissed_patterns": [], "feedback": []}

    def _save_local(self, data: dict[str, list[dict[str, Any]]]) -> None:
        self._local_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")

    async def check_connection(self, settings: Settings | None = None) -> tuple[bool, str]:
        cfg = settings or get_settings()
        if not cfg.has_mongodb_uri:
            return False, "local-fallback"

        def _ping() -> tuple[bool, str]:
            db = self._get_db(cfg)
            if db is None:
                return False, "local-fallback"
            db.command("ping")
            return True, f"mongodb:{cfg.mongodb_db_name}"

        try:
            return await asyncio.to_thread(_ping)
        except Exception as exc:
            logger.warning("MongoDB Atlas ping failed (falling back to local store): %s", exc)
            return False, f"local-fallback ({type(exc).__name__})"

    async def save_review(
        self,
        report: ReviewReport,
        settings: Settings | None = None,
    ) -> Literal["mongodb", "local"]:
        cfg = settings or get_settings()
        doc = report.model_dump()
        doc["persisted_to"] = "mongodb"

        def _insert_mongo() -> bool:
            db = self._get_db(cfg)
            if db is None:
                return False
            db["reviews"].replace_one({"review_id": report.review_id}, doc, upsert=True)
            return True

        try:
            if await asyncio.to_thread(_insert_mongo):
                return "mongodb"
        except Exception as exc:
            logger.warning("MongoDB save_review failed (using local fallback): %s", exc)

        def _insert_local() -> None:
            store = self._load_local()
            doc["persisted_to"] = "local"
            store["reviews"] = [r for r in store["reviews"] if r.get("review_id") != report.review_id]
            store["reviews"].insert(0, doc)
            store["reviews"] = store["reviews"][:50]
            self._save_local(store)

        await asyncio.to_thread(_insert_local)
        return "local"

    async def list_reviews(
        self,
        limit: int = 20,
        settings: Settings | None = None,
    ) -> list[ReviewSummaryItem]:
        cfg = settings or get_settings()

        def _to_summary(doc: dict[str, Any]) -> ReviewSummaryItem:
            funnel = doc.get("funnel") or {}
            token_usage = doc.get("token_usage") or {}
            return ReviewSummaryItem(
                review_id=str(doc.get("review_id") or ""),
                created_at=str(doc.get("created_at") or ""),
                pr_title=str(doc.get("pr_title") or "Pull Request Review"),
                repo_key=str(doc.get("repo_key") or "local/custom"),
                pr_number=doc.get("pr_number"),
                risk_score=int(doc.get("risk_score") or 0),
                merge_recommendation=doc.get("merge_recommendation") or "APPROVE",
                verified_count=int(funnel.get("verified_count") or len(doc.get("verified_findings") or [])),
                rejected_count=int(funnel.get("rejected_count") or len(doc.get("rejected_findings") or [])),
                review_mode=doc.get("review_mode") or "cross_model",
                estimated_cost_usd=float(token_usage.get("estimated_cost_usd") or 0.0),
                total_latency_ms=int(doc.get("total_latency_ms") or 0),
                persisted_to=doc.get("persisted_to") or "mongodb",
            )

        def _query_mongo() -> list[ReviewSummaryItem] | None:
            db = self._get_db(cfg)
            if db is None:
                return None
            cursor = db["reviews"].find({}, {"_id": 0}).sort("created_at", DESCENDING).limit(limit)
            return [_to_summary(d) for d in cursor]

        try:
            mongo_items = await asyncio.to_thread(_query_mongo)
            if mongo_items is not None:
                return mongo_items
        except Exception as exc:
            logger.warning("MongoDB list_reviews failed (using local fallback): %s", exc)

        store = await asyncio.to_thread(self._load_local)
        return [_to_summary(d) for d in store["reviews"][:limit]]

    async def get_review(
        self,
        review_id: str,
        settings: Settings | None = None,
    ) -> ReviewReport | None:
        cfg = settings or get_settings()

        def _query_mongo() -> dict[str, Any] | None:
            db = self._get_db(cfg)
            if db is None:
                return None
            return db["reviews"].find_one({"review_id": review_id}, {"_id": 0})

        try:
            doc = await asyncio.to_thread(_query_mongo)
            if doc is not None:
                return ReviewReport.model_validate(doc)
        except Exception as exc:
            logger.warning("MongoDB get_review failed (checking local fallback): %s", exc)

        store = await asyncio.to_thread(self._load_local)
        for item in store["reviews"]:
            if item.get("review_id") == review_id:
                return ReviewReport.model_validate(item)
        return None

    async def save_dismissed_pattern(
        self,
        repo_key: str,
        file: str,
        agent: str,
        title: str,
        explanation: str,
        reason: str,
        source: str = "user_feedback",
        settings: Settings | None = None,
    ) -> tuple[str, Literal["mongodb", "local"], str]:
        cfg = settings or get_settings()
        pattern_id = f"pat-{uuid.uuid4().hex[:10]}"
        embed_text = f"{repo_key} | {file} | {agent} | {title} | {explanation}"
        vectors, emb_model = await embed_texts([embed_text], input_type="document", settings=cfg)
        embedding = vectors[0] if vectors else []

        doc = {
            "pattern_id": pattern_id,
            "repo_key": repo_key,
            "file": file,
            "agent": agent,
            "title": title,
            "explanation": explanation,
            "reason": reason or "Dismissed as false positive by reviewer.",
            "source": source,
            "embedding_model": emb_model,
            "embedding": embedding,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        def _insert_mongo() -> bool:
            db = self._get_db(cfg)
            if db is None:
                return False
            db["dismissed_patterns"].insert_one(dict(doc))
            return True

        try:
            if await asyncio.to_thread(_insert_mongo):
                return pattern_id, "mongodb", emb_model
        except Exception as exc:
            logger.warning("MongoDB save_dismissed_pattern failed (using local fallback): %s", exc)

        def _insert_local() -> None:
            store = self._load_local()
            store["dismissed_patterns"].insert(0, doc)
            store["dismissed_patterns"] = store["dismissed_patterns"][:200]
            self._save_local(store)

        await asyncio.to_thread(_insert_local)
        return pattern_id, "local", emb_model

    async def save_feedback(
        self,
        review_id: str,
        repo_key: str,
        finding: EvaluatedFinding,
        action: Literal["helpful", "dismissed"],
        reason: str = "",
        settings: Settings | None = None,
    ) -> FeedbackResponse:
        cfg = settings or get_settings()
        fb_doc = {
            "feedback_id": f"fb-{uuid.uuid4().hex[:10]}",
            "review_id": review_id,
            "repo_key": repo_key,
            "finding_id": finding.id,
            "agent": finding.agent,
            "file": finding.file,
            "title": finding.title,
            "action": action,
            "reason": reason,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        stored_in: Literal["mongodb", "local"] = "local"

        def _insert_fb_mongo() -> bool:
            db = self._get_db(cfg)
            if db is None:
                return False
            db["feedback"].insert_one(dict(fb_doc))
            return True

        try:
            if await asyncio.to_thread(_insert_fb_mongo):
                stored_in = "mongodb"
        except Exception as exc:
            logger.warning("MongoDB save_feedback failed (using local fallback): %s", exc)

        if stored_in == "local":
            def _insert_fb_local() -> None:
                store = self._load_local()
                store["feedback"].insert(0, fb_doc)
                self._save_local(store)

            await asyncio.to_thread(_insert_fb_local)

        pattern_id: str | None = None
        embedded_with: str | None = None
        if action == "dismissed":
            pattern_id, pat_store, embedded_with = await self.save_dismissed_pattern(
                repo_key=repo_key,
                file=finding.file,
                agent=finding.agent,
                title=finding.title,
                explanation=finding.explanation,
                reason=reason or "Dismissed by developer as false positive.",
                source="user_feedback",
                settings=cfg,
            )
            stored_in = pat_store

        return FeedbackResponse(
            status="recorded",
            stored_in=stored_in,
            embedded_with=embedded_with,
            pattern_id=pattern_id,
        )

    async def find_similar_dismissals(
        self,
        repo_key: str,
        candidates: list[Finding],
        top_k: int = 3,
        min_similarity: float = 0.72,
        settings: Settings | None = None,
    ) -> list[MemoryHit]:
        """Retrieve past dismissed false positives semantically similar to candidate findings."""
        if not candidates:
            return []

        cfg = settings or get_settings()
        query_texts = [
            f"{repo_key} | {c.file} | {c.agent} | {c.title} | {c.explanation}"
            for c in candidates
        ]
        query_vectors, emb_model = await embed_texts(query_texts, input_type="query", settings=cfg)
        if not query_vectors:
            return []

        def _search_mongo() -> list[MemoryHit] | None:
            db = self._get_db(cfg)
            if db is None:
                return None
            coll = db["dismissed_patterns"]
            hits_by_id: dict[str, MemoryHit] = {}

            # 1. Try native MongoDB Atlas $vectorSearch when index exists
            try:
                for qvec in query_vectors:
                    pipeline = [
                        {
                            "$vectorSearch": {
                                "index": VECTOR_INDEX_NAME,
                                "path": "embedding",
                                "queryVector": qvec,
                                "numCandidates": 30,
                                "limit": top_k,
                            }
                        },
                        {
                            "$project": {
                                "_id": 0,
                                "pattern_id": 1,
                                "repo_key": 1,
                                "file": 1,
                                "title": 1,
                                "reason": 1,
                                "score": {"$meta": "vectorSearchScore"},
                            }
                        },
                    ]
                    for doc in coll.aggregate(pipeline):
                        sim = float(doc.get("score") or 0.0)
                        if sim >= min_similarity:
                            pid = str(doc.get("pattern_id") or "")
                            if pid and (pid not in hits_by_id or sim > hits_by_id[pid].similarity):
                                hits_by_id[pid] = MemoryHit(
                                    pattern_id=pid,
                                    repo_key=str(doc.get("repo_key") or repo_key),
                                    file=str(doc.get("file") or ""),
                                    title=str(doc.get("title") or ""),
                                    reason=str(doc.get("reason") or ""),
                                    similarity=round(min(1.0, sim), 3),
                                )
                if hits_by_id:
                    return sorted(hits_by_id.values(), key=lambda h: -h.similarity)[:top_k]
            except Exception:
                # Atlas vector index not created yet — seamlessly fall back to exact cosine over Atlas docs
                pass

            docs = list(
                coll.find(
                    {"embedding_model": emb_model},
                    {"_id": 0, "pattern_id": 1, "repo_key": 1, "file": 1, "title": 1, "reason": 1, "embedding": 1},
                )
                .sort("created_at", DESCENDING)
                .limit(100)
            )
            for doc in docs:
                dvec = doc.get("embedding")
                if not isinstance(dvec, list) or not dvec:
                    continue
                best_sim = max(cosine_similarity(qvec, dvec) for qvec in query_vectors)
                if best_sim >= min_similarity:
                    pid = str(doc.get("pattern_id") or "")
                    hits_by_id[pid] = MemoryHit(
                        pattern_id=pid,
                        repo_key=str(doc.get("repo_key") or repo_key),
                        file=str(doc.get("file") or ""),
                        title=str(doc.get("title") or ""),
                        reason=str(doc.get("reason") or ""),
                        similarity=round(best_sim, 3),
                    )
            return sorted(hits_by_id.values(), key=lambda h: -h.similarity)[:top_k]

        try:
            mongo_hits = await asyncio.to_thread(_search_mongo)
            if mongo_hits is not None:
                return mongo_hits
        except Exception as exc:
            logger.warning("MongoDB find_similar_dismissals failed (using local fallback): %s", exc)

        # Local fallback cosine similarity
        store = await asyncio.to_thread(self._load_local)
        hits_by_id: dict[str, MemoryHit] = {}
        for doc in store["dismissed_patterns"]:
            if doc.get("embedding_model") != emb_model:
                continue
            dvec = doc.get("embedding")
            if not isinstance(dvec, list) or not dvec:
                continue
            best_sim = max(cosine_similarity(qvec, dvec) for qvec in query_vectors)
            if best_sim >= min_similarity:
                pid = str(doc.get("pattern_id") or "")
                hits_by_id[pid] = MemoryHit(
                    pattern_id=pid,
                    repo_key=str(doc.get("repo_key") or repo_key),
                    file=str(doc.get("file") or ""),
                    title=str(doc.get("title") or ""),
                    reason=str(doc.get("reason") or ""),
                    similarity=round(best_sim, 3),
                )
        return sorted(hits_by_id.values(), key=lambda h: -h.similarity)[:top_k]

    async def count_dismissed_patterns(self, settings: Settings | None = None) -> int:
        cfg = settings or get_settings()

        def _count_mongo() -> int | None:
            db = self._get_db(cfg)
            if db is None:
                return None
            return int(db["dismissed_patterns"].count_documents({}))

        try:
            cnt = await asyncio.to_thread(_count_mongo)
            if cnt is not None:
                return cnt
        except Exception:
            pass

        store = await asyncio.to_thread(self._load_local)
        return len(store["dismissed_patterns"])


memory_store = MemoryStore()

"""FastAPI v2 application exposing SSE streaming, MongoDB review history, feedback memory, real PR browsing, and GitHub review publishing."""

from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from config import get_settings
from diff_parser import DiffParseError
from github_client import (
    CURATED_REAL_REPOS,
    list_repo_pull_requests,
    publish_github_pr_review,
)
from graph import ReviewState, review_graph
from memory_store import memory_store
from sample_prs import get_sample_prs
from schemas import (
    FeedbackRequest,
    FeedbackResponse,
    PublishGitHubRequest,
    PublishGitHubResponse,
    RealPRItem,
    ReviewReport,
    ReviewRequest,
    ReviewSummaryItem,
    SamplePR,
)

settings = get_settings()

app = FastAPI(
    title="SentinelPR v2 — Multi-Agent PR Code Reviewer",
    version="2.0.0",
    description="Cross-model LangGraph specialists + AST static pre-pass + Adversarial Critic + MongoDB AI vector memory.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _build_initial_state(req: ReviewRequest) -> ReviewState:
    if not (req.sample_id or req.pr_url or req.raw_diff):
        raise HTTPException(
            status_code=400,
            detail="Provide one of 'sample_id', 'pr_url', or 'raw_diff'.",
        )
    cfg = get_settings()
    return {
        "pr_url": req.pr_url,
        "raw_diff": req.raw_diff,
        "sample_id": req.sample_id,
        "pr_title": req.pr_title or "",
        "repo_key": req.repo_key or "local/custom",
        "full_file_snippets": dict(req.full_file_context or {}),
        "review_mode": req.review_mode or cfg.review_mode,
        "enable_critic": req.enable_critic,
        "enable_static": req.enable_static,
        "enable_memory": req.enable_memory,
        "enable_full_context": req.enable_full_context,
        "persist_report": True,
        "raw_findings": [],
        "node_latencies_ms": {},
        "models_used": {},
        "token_usage_acc": {"input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0},
        "errors": [],
    }


@app.get("/health")
async def health() -> dict[str, Any]:
    cfg = get_settings()
    mongo_ok, mongo_label = await memory_store.check_connection(settings=cfg)
    dismissed_count = await memory_store.count_dismissed_patterns(settings=cfg)
    both_llm = bool(cfg.gemini_api_key.strip() and cfg.groq_api_key.strip())
    return {
        "status": "ok",
        "version": "2.0.0",
        "llm_provider": cfg.llm_provider,
        "review_mode": cfg.review_mode,
        "primary_model": cfg.gemini_model if cfg.llm_provider == "gemini" else cfg.groq_model,
        "fallback_model": cfg.gemini_fallback_model,
        "specialist_provider": "groq" if (cfg.review_mode == "cross_model" and both_llm) else cfg.llm_provider,
        "critic_provider": "gemini" if (cfg.review_mode == "cross_model" and both_llm) else cfg.llm_provider,
        "has_gemini_key": bool(cfg.gemini_api_key.strip()),
        "has_groq_key": bool(cfg.groq_api_key.strip()),
        "has_mongo_ai_key": cfg.has_mongo_ai_key,
        "voyage_model": cfg.voyage_model,
        "mongodb_connected": mongo_ok,
        "mongodb_status": mongo_label,
        "dismissed_patterns_count": dismissed_count,
        "has_github_token": cfg.has_github_token,
        "curated_real_repos": CURATED_REAL_REPOS,
    }


@app.get("/samples", response_model=list[SamplePR])
async def list_samples() -> list[SamplePR]:
    return get_sample_prs()


@app.get("/real-prs", response_model=list[RealPRItem])
async def get_real_prs(
    repo: str = Query(default="fastapi/fastapi", description="Public GitHub repository in owner/repo format"),
    limit: int = Query(default=6, ge=1, le=15),
) -> list[RealPRItem]:
    cfg = get_settings()
    try:
        return await list_repo_pull_requests(repo=repo, github_token=cfg.github_token, limit=limit)
    except DiffParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/reviews", response_model=list[ReviewSummaryItem])
async def list_review_history(limit: int = Query(default=20, ge=1, le=50)) -> list[ReviewSummaryItem]:
    return await memory_store.list_reviews(limit=limit)


@app.get("/reviews/{review_id}", response_model=ReviewReport)
async def get_review_by_id(review_id: str) -> ReviewReport:
    report = await memory_store.get_review(review_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Review '{review_id}' not found.")
    return report


@app.post("/reviews/{review_id}/feedback", response_model=FeedbackResponse)
async def submit_review_feedback(review_id: str, req: FeedbackRequest) -> FeedbackResponse:
    report = await memory_store.get_review(review_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Review '{review_id}' not found.")

    all_findings = list(report.verified_findings) + list(report.rejected_findings)
    target = next((f for f in all_findings if f.id == req.finding_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Finding '{req.finding_id}' not found in review '{review_id}'.")

    return await memory_store.save_feedback(
        review_id=review_id,
        repo_key=report.repo_key,
        finding=target,
        action=req.action,
        reason=req.reason.strip(),
    )


@app.post("/reviews/{review_id}/publish-github", response_model=PublishGitHubResponse)
async def publish_review_to_github(review_id: str, req: PublishGitHubRequest) -> PublishGitHubResponse:
    report = await memory_store.get_review(review_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Review '{review_id}' not found.")
    cfg = get_settings()
    try:
        return await publish_github_pr_review(
            report=report,
            github_token=cfg.github_token,
            dry_run=req.dry_run,
            event_override=req.event,
        )
    except DiffParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/review", response_model=ReviewReport)
async def run_review_sync(req: ReviewRequest) -> ReviewReport:
    initial_state = _build_initial_state(req)
    try:
        final_state = await review_graph.ainvoke(initial_state)
    except DiffParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Review pipeline failed: {exc}") from exc

    report = final_state.get("report")
    if report is None:
        raise HTTPException(status_code=500, detail="Pipeline completed without generating a report.")
    return report


@app.post("/review/stream")
async def stream_review(req: ReviewRequest) -> StreamingResponse:
    initial_state = _build_initial_state(req)

    async def event_generator() -> AsyncIterator[str]:
        started_at = time.perf_counter()
        emitted_final = False
        try:
            async for chunk in review_graph.astream(
                initial_state,
                stream_mode=["custom", "updates"],
            ):
                mode: str | None = None
                payload: Any = None

                if isinstance(chunk, tuple) and len(chunk) == 2:
                    mode, payload = chunk
                elif isinstance(chunk, dict) and "type" in chunk and "data" in chunk:
                    mode = chunk.get("type")
                    payload = chunk.get("data")

                if mode == "custom" and isinstance(payload, dict):
                    evt_name = str(payload.get("event") or "message")
                    evt_data = payload.get("data")
                    if not isinstance(evt_data, dict):
                        evt_data = {"value": evt_data}
                    if evt_name == "final_report":
                        emitted_final = True
                    yield _format_sse(evt_name, evt_data)

                elif mode == "updates" and isinstance(payload, dict) and not emitted_final:
                    synth = payload.get("synthesize_report")
                    if isinstance(synth, dict) and synth.get("report") is not None:
                        report_obj = synth["report"]
                        report_dict = (
                            report_obj.model_dump()
                            if hasattr(report_obj, "model_dump")
                            else report_obj
                        )
                        emitted_final = True
                        yield _format_sse("final_report", report_dict)

        except DiffParseError as exc:
            yield _format_sse("stream_error", {"message": str(exc)})
        except Exception as exc:
            yield _format_sse("stream_error", {"message": f"Unexpected pipeline error: {exc}"})
        finally:
            total_ms = int((time.perf_counter() - started_at) * 1000)
            yield _format_sse("done", {"total_latency_ms": total_ms})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

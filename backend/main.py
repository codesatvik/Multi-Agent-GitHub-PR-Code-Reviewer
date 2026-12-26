"""FastAPI application exposing /health, /samples, /review/stream (SSE), and /review."""

from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from config import get_settings
from diff_parser import DiffParseError
from graph import ReviewState, review_graph
from sample_prs import get_sample_prs
from schemas import ReviewReport, ReviewRequest, SamplePR

settings = get_settings()

app = FastAPI(
    title="SentinelPR — Multi-Agent PR Code Reviewer",
    version="1.0.0",
    description="Parallel LangGraph specialist code review agents with an Adversarial Critic.",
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
    return {
        "pr_url": req.pr_url,
        "raw_diff": req.raw_diff,
        "sample_id": req.sample_id,
        "pr_title": req.pr_title or "",
        "enable_critic": req.enable_critic,
        "raw_findings": [],
        "node_latencies_ms": {},
        "models_used": {},
        "errors": [],
    }


@app.get("/health")
async def health() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "status": "ok",
        "llm_provider": cfg.llm_provider,
        "primary_model": cfg.gemini_model if cfg.llm_provider == "gemini" else cfg.groq_model,
        "fallback_model": cfg.gemini_fallback_model,
        "has_gemini_key": bool(cfg.gemini_api_key.strip()),
        "has_groq_key": bool(cfg.groq_api_key.strip()),
    }


@app.get("/samples", response_model=list[SamplePR])
async def list_samples() -> list[SamplePR]:
    return get_sample_prs()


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

"""Offline unit and integration tests for v2 diff parser, AST analyzer, cross-model router, memory store, GitHub dry-run, and SSE."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import Settings  # noqa: E402
from diff_parser import (  # noqa: E402
    build_valid_lines_map,
    compute_file_priority,
    parse_unified_diff,
    should_skip_file,
)
from github_client import build_github_review_payload  # noqa: E402
import graph as graph_module  # noqa: E402
from llm import LLMCallResult, build_candidate_chain  # noqa: E402
from main import app  # noqa: E402
from memory_store import MemoryStore  # noqa: E402
from sample_prs import get_sample_pr_by_id, get_sample_prs  # noqa: E402
from schemas import (  # noqa: E402
    AgentFindingsOutput,
    CriticBatchOutput,
    CriticDecisionItem,
    EvaluatedFinding,
    Finding,
    FunnelStats,
    RawFindingInput,
    ReviewReport,
)
from static_analyzer import analyze_files_statically  # noqa: E402


def test_config_rejects_deprecated_gemini_25_flash_and_maps_aliases() -> None:
    default_cfg = Settings(
        mongodbai="al-test-voyage-key",
        endpoint="ai.mongodb.com",
        mongodbconnection="mongodb+srv://u:p@cluster.example.net/",
    )
    assert default_cfg.gemini_model == "gemini-helium"
    assert default_cfg.gemini_fallback_model == "gemini-3.8-flash"
    assert default_cfg.voyage_api_key == "al-test-voyage-key"
    assert default_cfg.normalized_mongo_ai_url == "https://ai.mongodb.com/v1/embeddings"
    assert default_cfg.mongodb_uri == "mongodb+srv://u:p@cluster.example.net/"

    with pytest.raises(ValueError, match="gemini-2.5-flash"):
        Settings(gemini_model="gemini-2.5-flash")


def test_config_reads_os_environ_first_over_dotenv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import config as config_module

    fake_env = tmp_path / ".env"
    fake_env.write_text("GEMINI_API_KEY=from-dotenv-file\n", encoding="utf-8")
    monkeypatch.setattr(config_module, "BACKEND_ENV_PATH", fake_env)
    monkeypatch.setattr(config_module, "ROOT_ENV_PATH", tmp_path / "missing.env")
    monkeypatch.setenv("GEMINI_API_KEY", "from-host-os-env")

    loaded = config_module.get_settings()
    assert loaded.gemini_api_key == "from-host-os-env"


def test_cross_model_routing_splits_specialists_and_critic() -> None:
    cfg = Settings(
        gemini_api_key="gem-key",
        groq_api_key="groq-key",
        review_mode="cross_model",
    )
    specialist_chain = build_candidate_chain(cfg, role="specialist", review_mode="cross_model")
    critic_chain = build_candidate_chain(cfg, role="critic", review_mode="cross_model")

    assert specialist_chain[0][0] == "groq"
    assert critic_chain[0][0] == "gemini"
    assert critic_chain[0][1] == "gemini-helium"


def test_parse_all_sample_prs_and_risk_priority_ordering() -> None:
    samples = get_sample_prs()
    assert len(samples) == 3
    assert compute_file_priority("app/api/auth.py") > compute_file_priority("tests/test_auth.py")

    checkout = get_sample_pr_by_id("express-mongo-checkout")
    assert checkout is not None
    files, skipped, truncated = parse_unified_diff(checkout.raw_diff)
    assert len(files) == 1
    assert skipped == []
    assert truncated is False
    assert files[0].path == "src/routes/checkout.js"
    valid_lines = build_valid_lines_map(files)["src/routes/checkout.js"]
    assert 12 in valid_lines and 22 in valid_lines


def test_diff_parser_skips_lockfiles_binaries_and_prioritizes_routes_under_budget() -> None:
    assert should_skip_file("package-lock.json") is True
    assert should_skip_file("frontend/dist/app.min.js") is True
    assert should_skip_file("assets/logo.png") is True

    mixed_diff = """diff --git a/tests/test_notes.py b/tests/test_notes.py
--- a/tests/test_notes.py
+++ b/tests/test_notes.py
@@ -1,2 +1,4 @@
 def test_one():
+    # padding comment to fill budget
+    assert True
     pass
diff --git a/app/api/auth.py b/app/api/auth.py
--- a/app/api/auth.py
+++ b/app/api/auth.py
@@ -1,2 +1,4 @@
 def auth():
+    x = 1
+    return x
     pass
"""
    files, _, truncated = parse_unified_diff(mixed_diff, max_chars=180)
    assert truncated is True
    assert len(files) == 1
    assert files[0].path == "app/api/auth.py"


def test_static_analyzer_catches_hardcoded_secret_and_sync_io_in_async() -> None:
    auth_pr = get_sample_pr_by_id("fastapi-auth-route")
    assert auth_pr is not None
    files, _, _ = parse_unified_diff(auth_pr.raw_diff)
    static_findings = analyze_files_statically(files)
    titles = " | ".join(f.title.lower() for f in static_findings)
    assert "hardcoded secret" in titles
    assert "blocking synchronous" in titles
    assert all(f.source == "static" and f.agent == "static_analyzer" for f in static_findings)


@pytest.mark.anyio
async def test_deduplicate_merges_overlap_but_preserves_distinct_domains() -> None:
    f1 = Finding(
        id="sec-1",
        agent="security_agent",
        file="src/routes/checkout.js",
        line_start=21,
        line_end=24,
        severity="CRITICAL",
        title="NoSQL Injection via unvalidated couponCode",
        explanation="req.body.couponCode is passed directly to MongoDB findOne allowing operator injection.",
        suggested_fix="Validate typeof couponCode === 'string'.",
    )
    f2_dup = Finding(
        id="sec-2",
        agent="security_agent",
        file="src/routes/checkout.js",
        line_start=22,
        line_end=24,
        severity="HIGH",
        title="MongoDB operator injection on couponCode",
        explanation="Untrusted couponCode object in findOne.",
        suggested_fix="Cast to string.",
    )
    f3_distinct = Finding(
        id="perf-1",
        agent="performance_agent",
        file="src/routes/checkout.js",
        line_start=25,
        line_end=30,
        severity="HIGH",
        title="N+1 sequential database queries inside checkout loop",
        explanation="Awaiting findOne inside a for-of loop causes N+1 roundtrips to MongoDB.",
        suggested_fix="Batch load products with $in.",
    )

    result = await graph_module.deduplicate_findings_node(
        {"raw_findings": [f1, f2_dup, f3_distinct]}
    )
    deduped = result["deduplicated_findings"]
    assert len(deduped) == 2
    assert {f.id for f in deduped} == {"sec-1", "perf-1"}


@pytest.mark.anyio
async def test_memory_store_local_fallback_persists_and_retrieves_similar_dismissal(tmp_path: Path) -> None:
    store = MemoryStore(local_path=tmp_path / "mem.json")
    offline_cfg = Settings(mongodb_uri="", mongodbconnection="", voyage_api_key="", mongodbai="", gemini_api_key="")

    pat_id, backend, emb_model = await store.save_dismissed_pattern(
        repo_key="acme/checkout",
        file="src/utils/orderSummary.ts",
        agent="performance_agent",
        title="Intl.NumberFormat created inside function",
        explanation="Constructing Intl.NumberFormat per call may allocate.",
        reason="Intentional formatting helper; negligible overhead.",
        settings=offline_cfg,
    )
    assert pat_id.startswith("pat-")
    assert backend == "local"
    assert emb_model == "local:hash-trigram"

    candidate = Finding(
        id="perf-1",
        agent="performance_agent",
        file="src/utils/orderSummary.ts",
        line_start=40,
        line_end=43,
        severity="LOW",
        title="Intl.NumberFormat instantiated on each call",
        explanation="Constructing Intl.NumberFormat inside calculateOrderSummary.",
        suggested_fix="Cache formatter.",
    )
    hits = await store.find_similar_dismissals(
        repo_key="acme/checkout",
        candidates=[candidate],
        min_similarity=0.35,
        settings=offline_cfg,
    )
    assert len(hits) == 1
    assert hits[0].pattern_id == pat_id


def test_github_publish_dry_run_payload_formats_suggestion_blocks() -> None:
    checkout = get_sample_pr_by_id("express-mongo-checkout")
    assert checkout is not None
    files, _, _ = parse_unified_diff(checkout.raw_diff)
    report = ReviewReport(
        review_id="rev-test1",
        created_at="2026-12-26T00:00:00Z",
        pr_title="Checkout",
        pr_source="https://github.com/acme/shop/pull/42",
        repo_key="acme/shop",
        pr_html_url="https://github.com/acme/shop/pull/42",
        risk_score=75,
        merge_recommendation="BLOCK",
        summary="1 critical defect.",
        funnel=FunnelStats(raw_findings_count=1, deduplicated_count=1, verified_count=1),
        verified_findings=[
            EvaluatedFinding(
                id="sec-1",
                agent="security_agent",
                source="llm",
                file="src/routes/checkout.js",
                line_start=22,
                line_end=25,
                severity="CRITICAL",
                title="NoSQL Injection",
                explanation="Unvalidated couponCode.",
                evidence_trace="req.body.couponCode -> L23 findOne -> operator injection",
                suggested_fix="Validate string type.",
                before_code="code: couponCode,",
                after_code="code: String(couponCode),",
                verdict="APPROVE",
                confidence=96,
                rejection_category="VERIFIED",
                critic_reasoning="Confirmed unvalidated object reaches MongoDB filter.",
            )
        ],
        files=files,
    )
    payload = build_github_review_payload(report)
    assert payload["event"] == "REQUEST_CHANGES"
    assert len(payload["comments"]) == 1
    assert payload["comments"][0]["line"] == 25
    assert "```suggestion" in payload["comments"][0]["body"]


def test_full_v2_sse_stream_with_mocked_llm_and_fault_tolerance(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify 9-node v2 DAG, static analyzer, cross-model telemetry, typed rejection categories, and fault resilience."""
    test_store = MemoryStore(local_path=tmp_path / "test_mem.json")
    monkeypatch.setattr(graph_module, "memory_store", test_store)
    import main as main_module
    monkeypatch.setattr(main_module, "memory_store", test_store)

    async def fake_invoke_structured(
        schema,
        system_prompt,
        user_prompt,
        settings=None,
        role="specialist",
        review_mode=None,
    ):
        if schema is AgentFindingsOutput:
            if "Security Engineer" in system_prompt:
                return LLMCallResult(
                    parsed=AgentFindingsOutput(
                        findings=[
                            RawFindingInput(
                                file="src/routes/checkout.js",
                                line_start=21,
                                line_end=25,
                                severity="CRITICAL",
                                title="NoSQL Injection in coupon lookup",
                                explanation="couponCode is passed directly into MongoDB findOne without type checking.",
                                evidence_trace="req.body.couponCode -> L23 findOne -> operator injection",
                                suggested_fix="Ensure typeof couponCode === 'string'.",
                                before_code="code: couponCode,",
                                after_code="code: String(couponCode),",
                            ),
                            RawFindingInput(
                                file="src/routes/checkout.js",
                                line_start=999,
                                line_end=1001,
                                severity="LOW",
                                title="Hallucinated line issue",
                                explanation="Line 999 does not exist in this diff.",
                                suggested_fix="Remove invalid reference to non-existent line.",
                            ),
                        ]
                    ),
                    model_label="groq:openai/gpt-oss-120b",
                    input_tokens=450,
                    output_tokens=180,
                    estimated_cost_usd=0.000175,
                )
            if "correctness, concurrency" in system_prompt:
                raise RuntimeError("Simulated transient 429 from provider")
            if "Performance Engineer" in system_prompt:
                return LLMCallResult(
                    parsed=AgentFindingsOutput(
                        findings=[
                            RawFindingInput(
                                file="src/routes/checkout.js",
                                line_start=31,
                                line_end=35,
                                severity="HIGH",
                                title="N+1 query inside checkout items loop",
                                explanation="Sequential findOne calls inside for-of loop.",
                                evidence_trace="for (item of items) -> L33/L34 await findOne -> N+1 DB queries",
                                suggested_fix="Batch fetch with $in.",
                            ),
                            RawFindingInput(
                                file="src/routes/checkout.js",
                                line_start=55,
                                line_end=57,
                                severity="LOW",
                                title="Minor nitpick on roundCurrency",
                                explanation="Could use integer cents instead of float rounding.",
                                suggested_fix="Optional refactor.",
                            ),
                        ]
                    ),
                    model_label="groq:openai/gpt-oss-120b",
                    input_tokens=420,
                    output_tokens=160,
                    estimated_cost_usd=0.000159,
                )

        if schema is CriticBatchOutput:
            return LLMCallResult(
                parsed=CriticBatchOutput(
                    decisions=[
                        CriticDecisionItem(
                            finding_id="sec-1",
                            verdict="APPROVE",
                            confidence=95,
                            rejection_category="VERIFIED",
                            critic_reasoning="Verified unvalidated req.body.couponCode passed directly to findOne.",
                        ),
                        CriticDecisionItem(
                            finding_id="sec-2",
                            verdict="APPROVE",
                            confidence=90,
                            rejection_category="VERIFIED",
                            critic_reasoning="Deterministic diff-line guard must reject this anyway.",
                        ),
                        CriticDecisionItem(
                            finding_id="perf-1",
                            verdict="APPROVE",
                            confidence=88,
                            rejection_category="VERIFIED",
                            critic_reasoning="Verified sequential await findOne calls inside items loop.",
                        ),
                        CriticDecisionItem(
                            finding_id="perf-2",
                            verdict="REJECT",
                            confidence=30,
                            rejection_category="NITPICK",
                            critic_reasoning="Stylistic preference; roundCurrency is clean and not a bottleneck.",
                        ),
                    ]
                ),
                model_label="gemini:gemini-helium",
                input_tokens=600,
                output_tokens=210,
                estimated_cost_usd=0.000216,
            )
        raise AssertionError(f"Unexpected schema {schema}")

    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke_structured)
    # Disable real MongoDB connection during offline unit test
    monkeypatch.setenv("MONGODB_URI", "")
    monkeypatch.setenv("MONGODBCONNECTION", "")

    client = TestClient(app)

    with client.stream(
        "POST",
        "/review/stream",
        json={"sample_id": "express-mongo-checkout", "enable_memory": False},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]

        events: list[tuple[str, dict]] = []
        current_event = None
        for raw_line in resp.iter_lines():
            if raw_line.startswith("event: "):
                current_event = raw_line[len("event: ") :].strip()
            elif raw_line.startswith("data: ") and current_event:
                events.append((current_event, json.loads(raw_line[len("data: ") :])))
                current_event = None

    event_names = [name for name, _ in events]
    assert "diff_parsed" in event_names
    assert "node_error" in event_names
    assert "final_report" in event_names
    assert event_names[-1] == "done"

    final_report = next(data for name, data in events if name == "final_report")
    assert final_report["review_id"].startswith("rev-")
    assert final_report["merge_recommendation"] == "BLOCK"
    assert final_report["token_usage"]["total_tokens"] == 450 + 180 + 420 + 160 + 600 + 210
    assert final_report["funnel"]["verified_count"] == 2
    assert final_report["funnel"]["rejected_count"] == 2

    rejected_by_id = {f["id"]: f for f in final_report["rejected_findings"]}
    assert rejected_by_id["sec-2"]["rejection_category"] == "HALLUCINATED_LINE"
    assert rejected_by_id["perf-2"]["rejection_category"] == "NITPICK"

    # Verify history & dry-run publish endpoints work on persisted review
    hist = client.get("/reviews")
    assert hist.status_code == 200
    assert any(r["review_id"] == final_report["review_id"] for r in hist.json())

    pub = client.post(
        f"/reviews/{final_report['review_id']}/publish-github",
        json={"dry_run": True},
    )
    assert pub.status_code == 200
    assert pub.json()["dry_run"] is True
    assert pub.json()["comments_count"] == 2

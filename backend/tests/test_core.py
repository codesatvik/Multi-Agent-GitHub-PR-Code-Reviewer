"""Offline unit and integration tests for diff parsing, deduplication, LangGraph, and SSE."""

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
from diff_parser import build_valid_lines_map, parse_unified_diff, should_skip_file  # noqa: E402
import graph as graph_module  # noqa: E402
from main import app  # noqa: E402
from sample_prs import get_sample_pr_by_id, get_sample_prs  # noqa: E402
from schemas import (  # noqa: E402
    AgentFindingsOutput,
    CriticBatchOutput,
    CriticDecisionItem,
    EvaluatedFinding,
    Finding,
    RawFindingInput,
)


def test_config_rejects_deprecated_gemini_25_flash() -> None:
    default_cfg = Settings()
    assert default_cfg.gemini_model == "gemini-helium"
    assert default_cfg.gemini_fallback_model == "gemini-3.8-flash"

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


def test_parse_all_sample_prs_and_line_numbers() -> None:
    samples = get_sample_prs()
    assert len(samples) == 3

    checkout = get_sample_pr_by_id("express-mongo-checkout")
    assert checkout is not None
    files, skipped, truncated = parse_unified_diff(checkout.raw_diff)
    assert len(files) == 1
    assert skipped == []
    assert truncated is False
    assert files[0].path == "src/routes/checkout.js"
    assert files[0].language == "javascript"

    valid_lines = build_valid_lines_map(files)["src/routes/checkout.js"]
    # Verify key lines exist in parsed new-file line numbers
    assert 12 in valid_lines
    assert 22 in valid_lines
    assert "+L" in files[0].annotated_diff


def test_diff_parser_skips_lockfiles_binaries_minified_and_truncates() -> None:
    assert should_skip_file("package-lock.json") is True
    assert should_skip_file("frontend/dist/app.min.js") is True
    assert should_skip_file("assets/logo.png") is True
    assert should_skip_file("src/routes/checkout.js") is False

    mixed_diff = """diff --git a/package-lock.json b/package-lock.json
--- a/package-lock.json
+++ b/package-lock.json
@@ -1,2 +1,3 @@
 {
+  "lockfileVersion": 3
 }
diff --git a/assets/banner.png b/assets/banner.png
Binary files a/assets/banner.png and b/assets/banner.png differ
diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1,2 +1,4 @@
 def hello():
+    x = 1
+    return x
     pass
"""
    files, skipped, truncated = parse_unified_diff(mixed_diff, max_chars=5000)
    assert len(files) == 1
    assert files[0].path == "src/app.py"
    assert "package-lock.json" in skipped
    assert "assets/banner.png" in skipped
    assert truncated is False

    # Token budget truncation test
    _, _, is_truncated = parse_unified_diff(mixed_diff, max_chars=20)
    assert is_truncated is True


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


def test_compute_risk_and_recommendation() -> None:
    score_clean, rec_clean = graph_module.compute_risk_and_recommendation([])
    assert score_clean == 0
    assert rec_clean == "APPROVE"

    crit = EvaluatedFinding(
        id="sec-1",
        agent="security_agent",
        file="app.py",
        line_start=10,
        line_end=12,
        severity="CRITICAL",
        title="Hardcoded JWT secret",
        explanation="Secret key committed in source.",
        suggested_fix="Load from env.",
        verdict="APPROVE",
        confidence=95,
        critic_reasoning="Verified hardcoded string.",
    )
    score_crit, rec_crit = graph_module.compute_risk_and_recommendation([crit])
    assert score_crit == 38
    assert rec_crit == "BLOCK"


def test_full_sse_stream_with_mocked_llm_and_fault_tolerance(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify parallel fan-out, Critic splitting, hallucinated line rejection, and single-agent fault resilience."""

    async def fake_invoke_structured(schema, system_prompt, user_prompt, settings=None):
        if schema is AgentFindingsOutput:
            if "Security Engineer" in system_prompt:
                return (
                    AgentFindingsOutput(
                        findings=[
                            RawFindingInput(
                                file="src/routes/checkout.js",
                                line_start=21,
                                line_end=25,
                                severity="CRITICAL",
                                title="NoSQL Injection in coupon lookup",
                                explanation="couponCode is passed directly into MongoDB findOne without type checking.",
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
                    "gemini:gemini-helium",
                )
            if "correctness, concurrency" in system_prompt:
                # Simulate a single specialist agent crashing — must NOT crash SSE!
                raise RuntimeError("Simulated transient 429 from provider")
            if "Performance Engineer" in system_prompt:
                return (
                    AgentFindingsOutput(
                        findings=[
                            RawFindingInput(
                                file="src/routes/checkout.js",
                                line_start=31,
                                line_end=35,
                                severity="HIGH",
                                title="N+1 query inside checkout items loop",
                                explanation="Sequential findOne calls inside for-of loop.",
                                suggested_fix="Batch fetch with $in.",
                            ),
                            RawFindingInput(
                                file="src/routes/checkout.js",
                                line_start=50,
                                line_end=52,
                                severity="LOW",
                                title="Minor nitpick on roundCurrency",
                                explanation="Could use integer cents instead of float rounding.",
                                suggested_fix="Optional refactor.",
                            ),
                        ]
                    ),
                    "gemini:gemini-helium",
                )

        if schema is CriticBatchOutput:
            return (
                CriticBatchOutput(
                    decisions=[
                        CriticDecisionItem(
                            finding_id="sec-1",
                            verdict="APPROVE",
                            confidence=95,
                            critic_reasoning="Verified unvalidated req.body.couponCode passed directly to findOne.",
                        ),
                        CriticDecisionItem(
                            finding_id="sec-2",
                            verdict="APPROVE",
                            confidence=90,
                            critic_reasoning="Even if LLM tried to approve, deterministic diff-line guard must reject.",
                        ),
                        CriticDecisionItem(
                            finding_id="perf-1",
                            verdict="APPROVE",
                            confidence=88,
                            critic_reasoning="Verified sequential await findOne calls inside items loop.",
                        ),
                        CriticDecisionItem(
                            finding_id="perf-2",
                            verdict="REJECT",
                            confidence=30,
                            critic_reasoning="Stylistic preference; roundCurrency is clean and not a bottleneck.",
                        ),
                    ]
                ),
                "gemini:gemini-helium",
            )
        raise AssertionError(f"Unexpected schema {schema}")

    monkeypatch.setattr(graph_module, "invoke_structured", fake_invoke_structured)

    client = TestClient(app)

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["primary_model"] == "gemini-helium"

    samples_resp = client.get("/samples")
    assert samples_resp.status_code == 200
    assert len(samples_resp.json()) == 3

    with client.stream(
        "POST",
        "/review/stream",
        json={"sample_id": "express-mongo-checkout"},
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
    assert "node_error" in event_names  # logic_bug_agent simulated failure handled gracefully
    assert "final_report" in event_names
    assert event_names[-1] == "done"

    diff_parsed = next(data for name, data in events if name == "diff_parsed")
    assert diff_parsed["pr_number"] == 142
    assert diff_parsed["branch_name"] == "feat/checkout-coupons"
    assert diff_parsed["commit_sha"] == "a9f3c21"
    assert diff_parsed["total_additions"] > 0

    final_report = next(data for name, data in events if name == "final_report")
    assert final_report["merge_recommendation"] == "BLOCK"
    assert final_report["pr_number"] == 142
    assert final_report["branch_name"] == "feat/checkout-coupons"
    assert final_report["commit_sha"] == "a9f3c21"
    assert final_report["funnel"]["verified_count"] == 2
    assert final_report["funnel"]["rejected_count"] == 2
    assert len(final_report["errors"]) == 1
    assert "logic_bug_agent" in final_report["errors"][0]

    verified_ids = {f["id"] for f in final_report["verified_findings"]}
    rejected_ids = {f["id"] for f in final_report["rejected_findings"]}
    assert verified_ids == {"sec-1", "perf-1"}
    assert rejected_ids == {"sec-2", "perf-2"}

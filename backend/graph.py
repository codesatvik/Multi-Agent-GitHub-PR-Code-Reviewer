"""v2 LangGraph StateGraph: Context Enrichment + Parallel (Static AST + 3 LLM Specialists) + Cross-Model Adversarial Critic + MongoDB Memory."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import operator
import re
import time
from typing import Annotated, Any, TypedDict
import uuid

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from config import get_settings
from diff_parser import (
    DiffParseError,
    build_valid_lines_map,
    format_diff_for_llm,
    normalize_diff_path,
    parse_unified_diff,
)
from github_client import fetch_full_file_contexts, fetch_github_pr_bundle
from llm import invoke_structured
from memory_store import memory_store
from prompts import (
    ADVERSARIAL_CRITIC_SYSTEM_PROMPT,
    LOGIC_BUG_SYSTEM_PROMPT,
    PERFORMANCE_SYSTEM_PROMPT,
    SECURITY_SYSTEM_PROMPT,
    build_critic_user_prompt,
    build_specialist_user_prompt,
)
from sample_prs import get_sample_pr_by_id
from schemas import (
    AgentFindingsOutput,
    AgentName,
    CriticBatchOutput,
    EvaluatedFinding,
    Finding,
    FunnelStats,
    MemoryHit,
    MergeRecommendation,
    ParsedFileDiff,
    RejectionCategory,
    ReviewMode,
    ReviewReport,
    Severity,
    TokenUsage,
)
from static_analyzer import analyze_files_statically


def _merge_dicts(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    merged = dict(left)
    merged.update(right)
    return merged


def _merge_token_usage(left: dict[str, float], right: dict[str, float]) -> dict[str, float]:
    return {
        "input_tokens": int(left.get("input_tokens", 0)) + int(right.get("input_tokens", 0)),
        "output_tokens": int(left.get("output_tokens", 0)) + int(right.get("output_tokens", 0)),
        "estimated_cost_usd": round(
            float(left.get("estimated_cost_usd", 0.0)) + float(right.get("estimated_cost_usd", 0.0)),
            6,
        ),
    }


class ReviewState(TypedDict, total=False):
    # Input
    pr_url: str | None
    raw_diff: str | None
    sample_id: str | None
    pr_title: str
    pr_source: str
    repo_key: str
    pr_html_url: str | None
    pr_number: int | None
    branch_name: str
    base_branch: str
    commit_sha: str
    full_commit_sha: str
    review_mode: ReviewMode
    enable_critic: bool
    enable_static: bool
    enable_memory: bool
    enable_full_context: bool
    persist_report: bool

    # Parsed diff & v2 context enrichment
    files: list[ParsedFileDiff]
    skipped_files: list[str]
    truncated: bool
    formatted_diff_prompt: str
    valid_lines_by_file: dict[str, list[int]]
    full_file_snippets: dict[str, str]
    raw_full_file_contents: dict[str, str]
    memory_hits_used: list[MemoryHit]
    dismissed_memory_total: int

    # Parallel fan-out reducer (Static AST + 3 LLM Specialists)
    raw_findings: Annotated[list[Finding], operator.add]

    # Fan-in & Critic outputs
    deduplicated_findings: list[Finding]
    verified_findings: list[EvaluatedFinding]
    rejected_findings: list[EvaluatedFinding]

    # Observability, token/cost telemetry & graceful fault aggregation
    node_latencies_ms: Annotated[dict[str, int], _merge_dicts]
    models_used: Annotated[dict[str, str], _merge_dicts]
    token_usage_acc: Annotated[dict[str, float], _merge_token_usage]
    errors: Annotated[list[str], operator.add]

    # Final synthesized report
    report: ReviewReport | None


SEVERITY_RANK: dict[Severity, int] = {
    "CRITICAL": 4,
    "HIGH": 3,
    "MEDIUM": 2,
    "LOW": 1,
}

SEVERITY_RISK_WEIGHT: dict[Severity, int] = {
    "CRITICAL": 40,
    "HIGH": 25,
    "MEDIUM": 12,
    "LOW": 5,
}

AGENT_ID_PREFIX: dict[AgentName, str] = {
    "security_agent": "sec",
    "logic_bug_agent": "log",
    "performance_agent": "perf",
    "static_analyzer": "ast",
}

_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")


def _emit(event: str, payload: dict[str, Any]) -> None:
    """Emit a custom SSE event via LangGraph stream writer when streaming is active."""
    try:
        writer = get_stream_writer()
        if writer is not None:
            writer({"event": event, "data": payload})
    except Exception:
        pass


def _now_ms() -> int:
    return int(time.perf_counter() * 1000)


async def parse_diff_node(state: ReviewState) -> dict[str, Any]:
    start = _now_ms()
    _emit("node_started", {"node": "parse_diff", "timestamp_ms": int(time.time() * 1000)})
    settings = get_settings()

    sample_id = state.get("sample_id")
    pr_url = state.get("pr_url")
    raw_diff = state.get("raw_diff")
    pr_title = state.get("pr_title") or ""
    pr_source = "raw_diff"
    repo_key = state.get("repo_key") or "local/custom"
    pr_html_url: str | None = None
    pr_number: int | None = None
    branch_name = "feat/custom-diff"
    base_branch = "main"
    commit_sha = "HEAD"
    full_commit_sha = ""
    review_mode: ReviewMode = state.get("review_mode") or settings.review_mode

    if sample_id:
        sample = get_sample_pr_by_id(sample_id)
        if sample is None:
            raise DiffParseError(f"Unknown sample_id '{sample_id}'.")
        raw_diff = sample.raw_diff
        pr_title = pr_title or sample.title
        pr_source = f"sample:{sample.id}"
        repo_key = f"sentinel-samples/{sample.id}"
        pr_number = sample.pr_number
        branch_name = sample.branch_name
        base_branch = sample.base_branch
        commit_sha = sample.commit_sha
    elif pr_url:
        bundle = await fetch_github_pr_bundle(pr_url, github_token=settings.github_token)
        raw_diff = bundle.raw_diff
        pr_title = pr_title or bundle.pr_title
        pr_source = bundle.pr_html_url
        repo_key = bundle.repo_key
        pr_html_url = bundle.pr_html_url
        pr_number = bundle.pr_number
        branch_name = bundle.branch_name
        base_branch = bundle.base_branch
        commit_sha = bundle.commit_sha
        full_commit_sha = bundle.full_commit_sha
    elif raw_diff:
        pr_title = pr_title or "Custom Unified Diff Review"
        pr_source = "raw_diff"
        branch_name = "local/patch"
        commit_sha = hashlib.sha256(raw_diff.encode("utf-8")).hexdigest()[:7]
    else:
        raise DiffParseError("Provide one of sample_id, pr_url, or raw_diff.")

    files, skipped_files, truncated = parse_unified_diff(raw_diff, max_chars=settings.max_diff_chars)
    formatted_diff_prompt = format_diff_for_llm(files)
    valid_lines_by_file = build_valid_lines_map(files)
    total_additions = sum(f.additions for f in files)
    total_deletions = sum(f.deletions for f in files)
    latency_ms = max(1, _now_ms() - start)

    _emit(
        "diff_parsed",
        {
            "pr_title": pr_title,
            "pr_source": pr_source,
            "repo_key": repo_key,
            "pr_html_url": pr_html_url,
            "pr_number": pr_number,
            "branch_name": branch_name,
            "base_branch": base_branch,
            "commit_sha": commit_sha,
            "review_mode": review_mode,
            "total_additions": total_additions,
            "total_deletions": total_deletions,
            "files": [f.model_dump() for f in files],
            "skipped_files": skipped_files,
            "truncated": truncated,
        },
    )
    _emit(
        "node_completed",
        {
            "node": "parse_diff",
            "latency_ms": latency_ms,
            "files_count": len(files),
            "skipped_count": len(skipped_files),
        },
    )

    return {
        "pr_title": pr_title,
        "pr_source": pr_source,
        "repo_key": repo_key,
        "pr_html_url": pr_html_url,
        "pr_number": pr_number,
        "branch_name": branch_name,
        "base_branch": base_branch,
        "commit_sha": commit_sha,
        "full_commit_sha": full_commit_sha,
        "review_mode": review_mode,
        "files": files,
        "skipped_files": skipped_files,
        "truncated": truncated,
        "formatted_diff_prompt": formatted_diff_prompt,
        "valid_lines_by_file": valid_lines_by_file,
        "node_latencies_ms": {"parse_diff": latency_ms},
    }


async def context_enrichment_node(state: ReviewState) -> dict[str, Any]:
    """Fetch GitHub full-file surrounding context & inspect MongoDB vector memory availability."""
    start = _now_ms()
    _emit("node_started", {"node": "context_enrichment", "timestamp_ms": int(time.time() * 1000)})
    settings = get_settings()

    files = state.get("files") or []
    repo_key = state.get("repo_key") or "local/custom"
    full_sha = state.get("full_commit_sha") or ""
    enable_full_context = state.get("enable_full_context", True)
    enable_memory = state.get("enable_memory", True)

    snippets: dict[str, str] = dict(state.get("full_file_snippets") or {})
    raw_contents: dict[str, str] = dict(state.get("raw_full_file_contents") or {})

    if enable_full_context and full_sha and files and not snippets:
        try:
            fetched_snippets, fetched_raw = await fetch_full_file_contexts(
                repo_key=repo_key,
                ref_sha=full_sha,
                files=files,
                github_token=settings.github_token,
            )
            snippets.update(fetched_snippets)
            raw_contents.update(fetched_raw)
        except Exception:
            pass

    dismissed_total = 0
    if enable_memory:
        try:
            dismissed_total = await memory_store.count_dismissed_patterns(settings=settings)
        except Exception:
            dismissed_total = 0

    latency_ms = max(1, _now_ms() - start)
    _emit(
        "node_completed",
        {
            "node": "context_enrichment",
            "latency_ms": latency_ms,
            "full_context_files": list(snippets.keys()),
            "memory_patterns_indexed": dismissed_total,
        },
    )

    return {
        "full_file_snippets": snippets,
        "raw_full_file_contents": raw_contents,
        "dismissed_memory_total": dismissed_total,
        "node_latencies_ms": {"context_enrichment": latency_ms},
    }


async def static_analyzer_node(state: ReviewState) -> dict[str, Any]:
    """Deterministic Python AST + JS/TS rule pre-pass running in parallel at zero LLM cost."""
    start = _now_ms()
    _emit("node_started", {"node": "static_analyzer", "timestamp_ms": int(time.time() * 1000)})

    if not state.get("enable_static", True):
        latency_ms = max(1, _now_ms() - start)
        _emit(
            "node_completed",
            {
                "node": "static_analyzer",
                "latency_ms": latency_ms,
                "findings_count": 0,
                "model_used": "disabled",
            },
        )
        return {
            "raw_findings": [],
            "node_latencies_ms": {"static_analyzer": latency_ms},
        }

    files = state.get("files") or []
    raw_contents = state.get("raw_full_file_contents") or {}
    findings = analyze_files_statically(files, full_file_contents=raw_contents)
    latency_ms = max(1, _now_ms() - start)

    _emit(
        "node_completed",
        {
            "node": "static_analyzer",
            "latency_ms": latency_ms,
            "findings_count": len(findings),
            "model_used": "ast-rules:deterministic",
        },
    )
    return {
        "raw_findings": findings,
        "node_latencies_ms": {"static_analyzer": latency_ms},
        "models_used": {"static_analyzer": "ast-rules:deterministic"},
    }


async def _run_specialist_agent(
    state: ReviewState,
    agent_name: AgentName,
    system_prompt: str,
) -> dict[str, Any]:
    start = _now_ms()
    _emit("node_started", {"node": agent_name, "timestamp_ms": int(time.time() * 1000)})

    files = state.get("files") or []
    if not files:
        latency_ms = max(1, _now_ms() - start)
        _emit(
            "node_completed",
            {"node": agent_name, "latency_ms": latency_ms, "findings_count": 0},
        )
        return {
            "raw_findings": [],
            "node_latencies_ms": {agent_name: latency_ms},
        }

    pr_title = state.get("pr_title") or "Pull Request"
    formatted_diff = state.get("formatted_diff_prompt") or ""
    full_snippets = state.get("full_file_snippets") or {}
    review_mode = state.get("review_mode")
    user_prompt = build_specialist_user_prompt(pr_title, formatted_diff, full_file_snippets=full_snippets)

    try:
        call_result = await invoke_structured(
            schema=AgentFindingsOutput,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            role="specialist",
            review_mode=review_mode,
        )
        prefix = AGENT_ID_PREFIX[agent_name]
        findings = [
            Finding(
                id=f"{prefix}-{idx}",
                agent=agent_name,
                source="llm",
                file=normalize_diff_path(item.file),
                line_start=item.line_start,
                line_end=max(item.line_start, item.line_end),
                severity=item.severity,
                title=item.title.strip(),
                explanation=item.explanation.strip(),
                evidence_trace=item.evidence_trace.strip(),
                suggested_fix=item.suggested_fix.strip(),
                before_code=item.before_code.strip(),
                after_code=item.after_code.strip(),
            )
            for idx, item in enumerate(call_result.parsed.findings, start=1)
        ]
        latency_ms = max(1, _now_ms() - start)
        _emit(
            "node_completed",
            {
                "node": agent_name,
                "latency_ms": latency_ms,
                "findings_count": len(findings),
                "model_used": call_result.model_label,
                "input_tokens": call_result.input_tokens,
                "output_tokens": call_result.output_tokens,
            },
        )
        return {
            "raw_findings": findings,
            "node_latencies_ms": {agent_name: latency_ms},
            "models_used": {agent_name: call_result.model_label},
            "token_usage_acc": {
                "input_tokens": call_result.input_tokens,
                "output_tokens": call_result.output_tokens,
                "estimated_cost_usd": call_result.estimated_cost_usd,
            },
        }
    except Exception as exc:
        latency_ms = max(1, _now_ms() - start)
        error_msg = f"{agent_name} degraded: {exc}"
        _emit(
            "node_error",
            {
                "node": agent_name,
                "latency_ms": latency_ms,
                "error": error_msg,
                "findings_count": 0,
            },
        )
        return {
            "raw_findings": [],
            "node_latencies_ms": {agent_name: latency_ms},
            "errors": [error_msg],
        }


async def security_agent_node(state: ReviewState) -> dict[str, Any]:
    return await _run_specialist_agent(state, "security_agent", SECURITY_SYSTEM_PROMPT)


async def logic_bug_agent_node(state: ReviewState) -> dict[str, Any]:
    return await _run_specialist_agent(state, "logic_bug_agent", LOGIC_BUG_SYSTEM_PROMPT)


async def performance_agent_node(state: ReviewState) -> dict[str, Any]:
    return await _run_specialist_agent(state, "performance_agent", PERFORMANCE_SYSTEM_PROMPT)


def _tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _jaccard_similarity(a: Finding, b: Finding) -> float:
    tokens_a = _tokenize(f"{a.title} {a.explanation}")
    tokens_b = _tokenize(f"{b.title} {b.explanation}")
    if not tokens_a or not tokens_b:
        return 0.0
    union = tokens_a | tokens_b
    return len(tokens_a & tokens_b) / len(union)


def _ranges_overlap_or_near(a: Finding, b: Finding, tolerance: int = 2) -> bool:
    return a.line_start <= (b.line_end + tolerance) and b.line_start <= (a.line_end + tolerance)


def _is_duplicate_finding(a: Finding, b: Finding) -> bool:
    if normalize_diff_path(a.file) != normalize_diff_path(b.file):
        return False
    if not _ranges_overlap_or_near(a, b, tolerance=2):
        return False
    if a.agent == b.agent:
        return True
    # Merge overlapping AST static finding + LLM finding if they describe the same bug
    threshold = 0.20 if (a.source == "static" or b.source == "static") else 0.30
    return _jaccard_similarity(a, b) >= threshold


async def deduplicate_findings_node(state: ReviewState) -> dict[str, Any]:
    start = _now_ms()
    _emit("node_started", {"node": "deduplicate_findings", "timestamp_ms": int(time.time() * 1000)})

    raw_findings = list(state.get("raw_findings") or [])
    # Prioritize higher severity, deterministic AST evidence, and richer explanation
    ordered = sorted(
        raw_findings,
        key=lambda f: (
            -SEVERITY_RANK[f.severity],
            0 if f.source == "static" else 1,
            -len(f.explanation),
            f.file,
            f.line_start,
        ),
    )

    deduped: list[Finding] = []
    for candidate in ordered:
        if any(_is_duplicate_finding(candidate, existing) for existing in deduped):
            continue
        deduped.append(candidate)

    deduped.sort(key=lambda f: (-SEVERITY_RANK[f.severity], f.file, f.line_start))
    latency_ms = max(1, _now_ms() - start)

    _emit(
        "node_completed",
        {
            "node": "deduplicate_findings",
            "latency_ms": latency_ms,
            "raw_findings_count": len(raw_findings),
            "deduplicated_count": len(deduped),
        },
    )

    return {
        "deduplicated_findings": deduped,
        "node_latencies_ms": {"deduplicate_findings": latency_ms},
    }


def _line_exists_in_diff(
    finding: Finding,
    valid_lines_by_file: dict[str, list[int]],
    tolerance: int = 1,
) -> bool:
    norm_file = normalize_diff_path(finding.file)
    valid_lines = valid_lines_by_file.get(norm_file)
    if not valid_lines:
        for path, lines in valid_lines_by_file.items():
            if path.endswith(f"/{norm_file}") or norm_file.endswith(f"/{path}"):
                valid_lines = lines
                break
    if not valid_lines:
        return False
    low = finding.line_start - tolerance
    high = finding.line_end + tolerance
    return any(low <= ln <= high for ln in valid_lines)


async def adversarial_critic_node(state: ReviewState) -> dict[str, Any]:
    start = _now_ms()
    _emit("node_started", {"node": "adversarial_critic", "timestamp_ms": int(time.time() * 1000)})

    settings = get_settings()
    threshold = settings.critic_confidence_threshold
    candidates = list(state.get("deduplicated_findings") or [])
    raw_findings = list(state.get("raw_findings") or [])
    raw_count = len(raw_findings)
    static_count = sum(1 for f in raw_findings if f.source == "static")
    enable_critic = state.get("enable_critic", True)
    enable_memory = state.get("enable_memory", True)
    repo_key = state.get("repo_key") or "local/custom"
    review_mode = state.get("review_mode")

    if not candidates:
        latency_ms = max(1, _now_ms() - start)
        _emit(
            "node_completed",
            {
                "node": "adversarial_critic",
                "latency_ms": latency_ms,
                "funnel": {
                    "raw_findings_count": raw_count,
                    "static_findings_count": static_count,
                    "deduplicated_count": 0,
                    "rejected_count": 0,
                    "verified_count": 0,
                },
            },
        )
        return {
            "verified_findings": [],
            "rejected_findings": [],
            "memory_hits_used": [],
            "node_latencies_ms": {"adversarial_critic": latency_ms},
        }

    if not enable_critic:
        verified = [
            EvaluatedFinding(
                **f.model_dump(),
                verdict="APPROVE",
                confidence=100,
                rejection_category="VERIFIED",
                critic_reasoning="Adversarial Critic bypassed (baseline evaluation mode).",
            )
            for f in candidates
        ]
        latency_ms = max(1, _now_ms() - start)
        _emit(
            "node_completed",
            {
                "node": "adversarial_critic",
                "latency_ms": latency_ms,
                "funnel": {
                    "raw_findings_count": raw_count,
                    "static_findings_count": static_count,
                    "deduplicated_count": len(candidates),
                    "rejected_count": 0,
                    "verified_count": len(verified),
                },
            },
        )
        return {
            "verified_findings": verified,
            "rejected_findings": [],
            "memory_hits_used": [],
            "node_latencies_ms": {"adversarial_critic": latency_ms},
        }

    # Query MongoDB AI vector memory for similar past team dismissals
    memory_hits: list[MemoryHit] = []
    if enable_memory and state.get("dismissed_memory_total", 0) > 0:
        try:
            memory_hits = await memory_store.find_similar_dismissals(
                repo_key=repo_key,
                candidates=candidates,
                top_k=3,
                min_similarity=0.72,
                settings=settings,
            )
        except Exception:
            memory_hits = []

    valid_lines_by_file = state.get("valid_lines_by_file") or {}
    line_check_map = {
        f.id: _line_exists_in_diff(f, valid_lines_by_file, tolerance=1) for f in candidates
    }
    strict_line_check_map = {
        f.id: _line_exists_in_diff(f, valid_lines_by_file, tolerance=2) for f in candidates
    }

    pr_title = state.get("pr_title") or "Pull Request"
    formatted_diff = state.get("formatted_diff_prompt") or ""
    full_snippets = state.get("full_file_snippets") or {}
    user_prompt = build_critic_user_prompt(
        pr_title=pr_title,
        formatted_diff=formatted_diff,
        candidates=candidates,
        line_check_map=line_check_map,
        full_file_snippets=full_snippets,
        memory_hits=memory_hits,
    )

    try:
        call_result = await invoke_structured(
            schema=CriticBatchOutput,
            system_prompt=ADVERSARIAL_CRITIC_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            role="critic",
            review_mode=review_mode,
        )
        decisions_by_id = {d.finding_id: d for d in call_result.parsed.decisions}

        verified: list[EvaluatedFinding] = []
        rejected: list[EvaluatedFinding] = []

        for finding in candidates:
            decision = decisions_by_id.get(finding.id)
            in_diff_strict = strict_line_check_map.get(finding.id, False)

            if not in_diff_strict:
                reason = (
                    decision.critic_reasoning
                    if decision and decision.verdict == "REJECT"
                    else f"Cited location {finding.file}:L{finding.line_start}-L{finding.line_end} does not match any parsed hunk in this PR diff."
                )
                rejected.append(
                    EvaluatedFinding(
                        **finding.model_dump(),
                        verdict="REJECT",
                        confidence=min(decision.confidence, 20) if decision else 15,
                        rejection_category="HALLUCINATED_LINE",
                        critic_reasoning=reason,
                    )
                )
                continue

            if decision is None:
                rejected.append(
                    EvaluatedFinding(
                        **finding.model_dump(),
                        verdict="REJECT",
                        confidence=50,
                        rejection_category="LOW_CONFIDENCE",
                        critic_reasoning="Critic omitted a verdict for this candidate; dropped defensively under strict verification threshold.",
                    )
                )
                continue

            if decision.verdict == "APPROVE" and decision.confidence >= threshold:
                verified.append(
                    EvaluatedFinding(
                        **finding.model_dump(),
                        verdict="APPROVE",
                        confidence=decision.confidence,
                        rejection_category="VERIFIED",
                        critic_reasoning=decision.critic_reasoning.strip(),
                    )
                )
            else:
                reason = decision.critic_reasoning.strip()
                cat: RejectionCategory = (
                    decision.rejection_category
                    if decision.rejection_category != "VERIFIED"
                    else "LOW_CONFIDENCE"
                )
                if decision.verdict == "APPROVE" and decision.confidence < threshold:
                    cat = "LOW_CONFIDENCE"
                    reason = (
                        f"Dropped by confidence gate ({decision.confidence}% < {threshold}% threshold). "
                        f"{reason}"
                    )
                rejected.append(
                    EvaluatedFinding(
                        **finding.model_dump(),
                        verdict="REJECT",
                        confidence=decision.confidence,
                        rejection_category=cat,
                        critic_reasoning=reason,
                    )
                )

        latency_ms = max(1, _now_ms() - start)
        funnel_payload = {
            "raw_findings_count": raw_count,
            "static_findings_count": static_count,
            "deduplicated_count": len(candidates),
            "rejected_count": len(rejected),
            "verified_count": len(verified),
        }
        _emit(
            "node_completed",
            {
                "node": "adversarial_critic",
                "latency_ms": latency_ms,
                "model_used": call_result.model_label,
                "memory_hits_count": len(memory_hits),
                "funnel": funnel_payload,
            },
        )
        return {
            "verified_findings": verified,
            "rejected_findings": rejected,
            "memory_hits_used": memory_hits,
            "node_latencies_ms": {"adversarial_critic": latency_ms},
            "models_used": {"adversarial_critic": call_result.model_label},
            "token_usage_acc": {
                "input_tokens": call_result.input_tokens,
                "output_tokens": call_result.output_tokens,
                "estimated_cost_usd": call_result.estimated_cost_usd,
            },
        }
    except Exception as exc:
        latency_ms = max(1, _now_ms() - start)
        error_msg = f"adversarial_critic degraded: {exc}"
        fallback_verified = [
            EvaluatedFinding(
                **f.model_dump(),
                verdict="APPROVE",
                confidence=threshold,
                rejection_category="VERIFIED",
                critic_reasoning="Critic unavailable due to LLM error; preserved with degraded warning.",
            )
            for f in candidates
            if strict_line_check_map.get(f.id, False)
        ]
        fallback_rejected = [
            EvaluatedFinding(
                **f.model_dump(),
                verdict="REJECT",
                confidence=15,
                rejection_category="HALLUCINATED_LINE",
                critic_reasoning="Cited file/line does not exist in parsed diff hunks.",
            )
            for f in candidates
            if not strict_line_check_map.get(f.id, False)
        ]
        _emit(
            "node_error",
            {
                "node": "adversarial_critic",
                "latency_ms": latency_ms,
                "error": error_msg,
                "funnel": {
                    "raw_findings_count": raw_count,
                    "static_findings_count": static_count,
                    "deduplicated_count": len(candidates),
                    "rejected_count": len(fallback_rejected),
                    "verified_count": len(fallback_verified),
                },
            },
        )
        return {
            "verified_findings": fallback_verified,
            "rejected_findings": fallback_rejected,
            "memory_hits_used": memory_hits,
            "node_latencies_ms": {"adversarial_critic": latency_ms},
            "errors": [error_msg],
        }


def compute_risk_and_recommendation(
    verified_findings: list[EvaluatedFinding],
) -> tuple[int, MergeRecommendation]:
    """Compute deterministic PR Risk Score (0-100) and Merge Recommendation."""
    if not verified_findings:
        return 0, "APPROVE"

    weighted_sum = 0.0
    critical_count = 0
    high_count = 0
    medium_count = 0

    for finding in verified_findings:
        weight = SEVERITY_RISK_WEIGHT[finding.severity]
        weighted_sum += weight * (finding.confidence / 100.0)
        if finding.severity == "CRITICAL":
            critical_count += 1
        elif finding.severity == "HIGH":
            high_count += 1
        elif finding.severity == "MEDIUM":
            medium_count += 1

    risk_score = min(100, max(0, round(weighted_sum)))

    if critical_count >= 1 or risk_score >= 70 or high_count >= 2:
        recommendation: MergeRecommendation = "BLOCK"
    elif high_count >= 1 or medium_count >= 1 or risk_score >= 25:
        recommendation = "REQUEST_CHANGES"
    else:
        recommendation = "APPROVE"

    return risk_score, recommendation


async def synthesize_report_node(state: ReviewState) -> dict[str, Any]:
    start = _now_ms()
    _emit("node_started", {"node": "synthesize_report", "timestamp_ms": int(time.time() * 1000)})

    verified = list(state.get("verified_findings") or [])
    rejected = list(state.get("rejected_findings") or [])
    raw_findings = list(state.get("raw_findings") or [])
    deduped = list(state.get("deduplicated_findings") or [])
    files = list(state.get("files") or [])
    skipped_files = list(state.get("skipped_files") or [])
    truncated = bool(state.get("truncated", False))
    latencies = dict(state.get("node_latencies_ms") or {})
    models_used = dict(state.get("models_used") or {})
    errors = list(state.get("errors") or [])
    token_acc = dict(state.get("token_usage_acc") or {})
    full_snippets = dict(state.get("full_file_snippets") or {})
    memory_hits = list(state.get("memory_hits_used") or [])

    in_tok = int(token_acc.get("input_tokens", 0))
    out_tok = int(token_acc.get("output_tokens", 0))
    token_usage = TokenUsage(
        input_tokens=in_tok,
        output_tokens=out_tok,
        total_tokens=in_tok + out_tok,
        estimated_cost_usd=round(float(token_acc.get("estimated_cost_usd", 0.0)), 6),
    )

    risk_score, recommendation = compute_risk_and_recommendation(verified)
    funnel = FunnelStats(
        raw_findings_count=len(raw_findings),
        static_findings_count=sum(1 for f in raw_findings if f.source == "static"),
        deduplicated_count=len(deduped),
        rejected_count=len(rejected),
        verified_count=len(verified),
    )

    if verified:
        sev_counts: dict[str, int] = {}
        for f in verified:
            sev_counts[f.severity] = sev_counts.get(f.severity, 0) + 1
        parts = [f"{sev_counts[s]} {s}" for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW") if s in sev_counts]
        summary = (
            f"Verified {len(verified)} issue(s) ({', '.join(parts)}) across {len(files)} file(s). "
            f"Adversarial Critic dismissed {len(rejected)} false positive(s) from {len(deduped)} candidate(s)."
        )
    else:
        if rejected:
            summary = (
                f"No verified defects found across {len(files)} file(s). "
                f"Adversarial Critic blocked {len(rejected)} false-positive alarm(s) — safe to approve."
            )
        else:
            summary = f"No defects detected across {len(files)} file(s) — clean diff ready to approve."

    latency_ms = max(1, _now_ms() - start)
    latencies["synthesize_report"] = latency_ms

    parallel_max = max(
        latencies.get("static_analyzer", 0),
        latencies.get("security_agent", 0),
        latencies.get("logic_bug_agent", 0),
        latencies.get("performance_agent", 0),
    )
    total_latency_ms = (
        latencies.get("parse_diff", 0)
        + latencies.get("context_enrichment", 0)
        + parallel_max
        + latencies.get("deduplicate_findings", 0)
        + latencies.get("adversarial_critic", 0)
        + latency_ms
    )

    review_id = f"rev-{uuid.uuid4().hex[:10]}"
    created_at = datetime.now(timezone.utc).isoformat()

    report = ReviewReport(
        review_id=review_id,
        created_at=created_at,
        pr_title=state.get("pr_title") or "Pull Request Review",
        pr_source=state.get("pr_source") or "raw_diff",
        repo_key=state.get("repo_key") or "local/custom",
        pr_html_url=state.get("pr_html_url"),
        pr_number=state.get("pr_number"),
        branch_name=state.get("branch_name") or "feat/pr-review",
        base_branch=state.get("base_branch") or "main",
        commit_sha=state.get("commit_sha") or "HEAD",
        total_additions=sum(f.additions for f in files),
        total_deletions=sum(f.deletions for f in files),
        review_mode=state.get("review_mode") or "cross_model",
        risk_score=risk_score,
        merge_recommendation=recommendation,
        summary=summary,
        funnel=funnel,
        verified_findings=verified,
        rejected_findings=rejected,
        files=files,
        skipped_files=skipped_files,
        truncated=truncated,
        full_file_context_files=list(full_snippets.keys()),
        memory_hits_used=memory_hits,
        token_usage=token_usage,
        persisted_to="none",
        node_latencies_ms=latencies,
        models_used=models_used,
        errors=errors,
        total_latency_ms=total_latency_ms,
    )

    if state.get("persist_report", True):
        try:
            persisted_to = await memory_store.save_review(report)
            report.persisted_to = persisted_to
        except Exception:
            report.persisted_to = "none"

    _emit(
        "node_completed",
        {
            "node": "synthesize_report",
            "latency_ms": latency_ms,
            "risk_score": risk_score,
            "merge_recommendation": recommendation,
            "persisted_to": report.persisted_to,
            "token_usage": token_usage.model_dump(),
        },
    )
    _emit("final_report", report.model_dump())

    return {
        "report": report,
        "node_latencies_ms": {"synthesize_report": latency_ms},
    }


def build_review_graph():
    """Construct and compile the v2 9-node Parallel Fan-Out / Fan-In + Cross-Model Adversarial Critic StateGraph."""
    builder = StateGraph(ReviewState)

    builder.add_node("parse_diff", parse_diff_node)
    builder.add_node("context_enrichment", context_enrichment_node)
    builder.add_node("static_analyzer", static_analyzer_node)
    builder.add_node("security_agent", security_agent_node)
    builder.add_node("logic_bug_agent", logic_bug_agent_node)
    builder.add_node("performance_agent", performance_agent_node)
    builder.add_node("deduplicate_findings", deduplicate_findings_node)
    builder.add_node("adversarial_critic", adversarial_critic_node)
    builder.add_node("synthesize_report", synthesize_report_node)

    builder.add_edge(START, "parse_diff")
    builder.add_edge("parse_diff", "context_enrichment")

    # Parallel fan-out: deterministic AST static analyzer + 3 LLM specialists
    builder.add_edge("context_enrichment", "static_analyzer")
    builder.add_edge("context_enrichment", "security_agent")
    builder.add_edge("context_enrichment", "logic_bug_agent")
    builder.add_edge("context_enrichment", "performance_agent")

    # Fan-in join barrier
    builder.add_edge(
        ["static_analyzer", "security_agent", "logic_bug_agent", "performance_agent"],
        "deduplicate_findings",
    )
    builder.add_edge("deduplicate_findings", "adversarial_critic")
    builder.add_edge("adversarial_critic", "synthesize_report")
    builder.add_edge("synthesize_report", END)

    return builder.compile()


review_graph = build_review_graph()

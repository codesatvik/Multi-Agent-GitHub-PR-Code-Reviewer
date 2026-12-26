"""LangGraph StateGraph implementing Parallel Fan-Out / Fan-In + Adversarial Critic."""

from __future__ import annotations

import hashlib
import operator
import re
import time
from typing import Annotated, Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from config import get_settings
from diff_parser import (
    DiffParseError,
    build_valid_lines_map,
    fetch_github_pr_diff,
    format_diff_for_llm,
    normalize_diff_path,
    parse_github_pr_url,
    parse_unified_diff,
)
from llm import invoke_structured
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
    MergeRecommendation,
    ParsedFileDiff,
    ReviewReport,
    Severity,
)


def _merge_dicts(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    merged = dict(left)
    merged.update(right)
    return merged


class ReviewState(TypedDict, total=False):
    # Input
    pr_url: str | None
    raw_diff: str | None
    sample_id: str | None
    pr_title: str
    pr_source: str
    pr_number: int | None
    branch_name: str
    base_branch: str
    commit_sha: str
    enable_critic: bool

    # Parsed diff
    files: list[ParsedFileDiff]
    skipped_files: list[str]
    truncated: bool
    formatted_diff_prompt: str
    valid_lines_by_file: dict[str, list[int]]

    # Parallel fan-out reducer
    raw_findings: Annotated[list[Finding], operator.add]

    # Fan-in & Critic outputs
    deduplicated_findings: list[Finding]
    verified_findings: list[EvaluatedFinding]
    rejected_findings: list[EvaluatedFinding]

    # Observability & graceful fault aggregation across parallel nodes
    node_latencies_ms: Annotated[dict[str, int], _merge_dicts]
    models_used: Annotated[dict[str, str], _merge_dicts]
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
}

_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")


def _emit(event: str, payload: dict[str, Any]) -> None:
    """Emit a custom SSE event via LangGraph stream writer when streaming is active."""
    try:
        writer = get_stream_writer()
        if writer is not None:
            writer({"event": event, "data": payload})
    except Exception:
        # Outside of astream(stream_mode=["custom", ...]) (e.g., direct unit tests / ainvoke)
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
    pr_number: int | None = None
    branch_name = "feat/custom-diff"
    base_branch = "main"
    commit_sha = "HEAD"

    if sample_id:
        sample = get_sample_pr_by_id(sample_id)
        if sample is None:
            raise DiffParseError(f"Unknown sample_id '{sample_id}'.")
        raw_diff = sample.raw_diff
        pr_title = pr_title or sample.title
        pr_source = f"sample:{sample.id}"
        pr_number = sample.pr_number
        branch_name = sample.branch_name
        base_branch = sample.base_branch
        commit_sha = sample.commit_sha
    elif pr_url:
        _, _, parsed_number = parse_github_pr_url(pr_url)
        raw_diff, fetched_title = await fetch_github_pr_diff(pr_url, github_token=settings.github_token)
        pr_title = pr_title or fetched_title
        pr_source = pr_url.strip()
        pr_number = parsed_number
        branch_name = f"pr/{parsed_number}"
        commit_sha = hashlib.sha256(raw_diff.encode("utf-8")).hexdigest()[:7]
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
            "pr_number": pr_number,
            "branch_name": branch_name,
            "base_branch": base_branch,
            "commit_sha": commit_sha,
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
        "pr_number": pr_number,
        "branch_name": branch_name,
        "base_branch": base_branch,
        "commit_sha": commit_sha,
        "files": files,
        "skipped_files": skipped_files,
        "truncated": truncated,
        "formatted_diff_prompt": formatted_diff_prompt,
        "valid_lines_by_file": valid_lines_by_file,
        "node_latencies_ms": {"parse_diff": latency_ms},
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
    user_prompt = build_specialist_user_prompt(pr_title, formatted_diff)

    try:
        output, model_label = await invoke_structured(
            schema=AgentFindingsOutput,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        prefix = AGENT_ID_PREFIX[agent_name]
        findings = [
            Finding(
                id=f"{prefix}-{idx}",
                agent=agent_name,
                file=normalize_diff_path(item.file),
                line_start=item.line_start,
                line_end=max(item.line_start, item.line_end),
                severity=item.severity,
                title=item.title.strip(),
                explanation=item.explanation.strip(),
                suggested_fix=item.suggested_fix.strip(),
                before_code=item.before_code.strip(),
                after_code=item.after_code.strip(),
            )
            for idx, item in enumerate(output.findings, start=1)
        ]
        latency_ms = max(1, _now_ms() - start)
        _emit(
            "node_completed",
            {
                "node": agent_name,
                "latency_ms": latency_ms,
                "findings_count": len(findings),
                "model_used": model_label,
            },
        )
        return {
            "raw_findings": findings,
            "node_latencies_ms": {agent_name: latency_ms},
            "models_used": {agent_name: model_label},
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
    return _jaccard_similarity(a, b) >= 0.30


async def deduplicate_findings_node(state: ReviewState) -> dict[str, Any]:
    start = _now_ms()
    _emit("node_started", {"node": "deduplicate_findings", "timestamp_ms": int(time.time() * 1000)})

    raw_findings = list(state.get("raw_findings") or [])
    # Prioritize higher severity and richer explanation when picking canonical finding
    ordered = sorted(
        raw_findings,
        key=lambda f: (-SEVERITY_RANK[f.severity], -len(f.explanation), f.file, f.line_start),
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
        # Also try suffix match in case model omitted a leading subdir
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
    raw_count = len(state.get("raw_findings") or [])
    enable_critic = state.get("enable_critic", True)

    if not candidates:
        latency_ms = max(1, _now_ms() - start)
        _emit(
            "node_completed",
            {
                "node": "adversarial_critic",
                "latency_ms": latency_ms,
                "funnel": {
                    "raw_findings_count": raw_count,
                    "deduplicated_count": 0,
                    "rejected_count": 0,
                    "verified_count": 0,
                },
            },
        )
        return {
            "verified_findings": [],
            "rejected_findings": [],
            "node_latencies_ms": {"adversarial_critic": latency_ms},
        }

    if not enable_critic:
        verified = [
            EvaluatedFinding(
                **f.model_dump(),
                verdict="APPROVE",
                confidence=100,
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
                    "deduplicated_count": len(candidates),
                    "rejected_count": 0,
                    "verified_count": len(verified),
                },
            },
        )
        return {
            "verified_findings": verified,
            "rejected_findings": [],
            "node_latencies_ms": {"adversarial_critic": latency_ms},
        }

    valid_lines_by_file = state.get("valid_lines_by_file") or {}
    line_check_map = {
        f.id: _line_exists_in_diff(f, valid_lines_by_file, tolerance=1) for f in candidates
    }
    strict_line_check_map = {
        f.id: _line_exists_in_diff(f, valid_lines_by_file, tolerance=2) for f in candidates
    }

    pr_title = state.get("pr_title") or "Pull Request"
    formatted_diff = state.get("formatted_diff_prompt") or ""
    user_prompt = build_critic_user_prompt(pr_title, formatted_diff, candidates, line_check_map)

    try:
        critic_output, model_label = await invoke_structured(
            schema=CriticBatchOutput,
            system_prompt=ADVERSARIAL_CRITIC_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
        decisions_by_id = {d.finding_id: d for d in critic_output.decisions}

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
                        critic_reasoning=decision.critic_reasoning.strip(),
                    )
                )
            else:
                reason = decision.critic_reasoning.strip()
                if decision.verdict == "APPROVE" and decision.confidence < threshold:
                    reason = (
                        f"Dropped by confidence gate ({decision.confidence}% < {threshold}% threshold). "
                        f"{reason}"
                    )
                rejected.append(
                    EvaluatedFinding(
                        **finding.model_dump(),
                        verdict="REJECT",
                        confidence=decision.confidence,
                        critic_reasoning=reason,
                    )
                )

        latency_ms = max(1, _now_ms() - start)
        funnel_payload = {
            "raw_findings_count": raw_count,
            "deduplicated_count": len(candidates),
            "rejected_count": len(rejected),
            "verified_count": len(verified),
        }
        _emit(
            "node_completed",
            {
                "node": "adversarial_critic",
                "latency_ms": latency_ms,
                "model_used": model_label,
                "funnel": funnel_payload,
            },
        )
        return {
            "verified_findings": verified,
            "rejected_findings": rejected,
            "node_latencies_ms": {"adversarial_critic": latency_ms},
            "models_used": {"adversarial_critic": model_label},
        }
    except Exception as exc:
        latency_ms = max(1, _now_ms() - start)
        error_msg = f"adversarial_critic degraded: {exc}"
        fallback_verified = [
            EvaluatedFinding(
                **f.model_dump(),
                verdict="APPROVE",
                confidence=threshold,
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
                    "deduplicated_count": len(candidates),
                    "rejected_count": len(fallback_rejected),
                    "verified_count": len(fallback_verified),
                },
            },
        )
        return {
            "verified_findings": fallback_verified,
            "rejected_findings": fallback_rejected,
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

    risk_score, recommendation = compute_risk_and_recommendation(verified)
    funnel = FunnelStats(
        raw_findings_count=len(raw_findings),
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
            f"Adversarial Critic filtered {len(rejected)} false positive(s) from {len(deduped)} candidate(s)."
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

    # Wall-clock estimate: parse + max(parallel specialists) + dedup + critic + synthesize
    parallel_max = max(
        latencies.get("security_agent", 0),
        latencies.get("logic_bug_agent", 0),
        latencies.get("performance_agent", 0),
    )
    total_latency_ms = (
        latencies.get("parse_diff", 0)
        + parallel_max
        + latencies.get("deduplicate_findings", 0)
        + latencies.get("adversarial_critic", 0)
        + latency_ms
    )

    report = ReviewReport(
        pr_title=state.get("pr_title") or "Pull Request Review",
        pr_source=state.get("pr_source") or "raw_diff",
        pr_number=state.get("pr_number"),
        branch_name=state.get("branch_name") or "feat/pr-review",
        base_branch=state.get("base_branch") or "main",
        commit_sha=state.get("commit_sha") or "HEAD",
        total_additions=sum(f.additions for f in files),
        total_deletions=sum(f.deletions for f in files),
        risk_score=risk_score,
        merge_recommendation=recommendation,
        summary=summary,
        funnel=funnel,
        verified_findings=verified,
        rejected_findings=rejected,
        files=files,
        skipped_files=skipped_files,
        truncated=truncated,
        node_latencies_ms=latencies,
        models_used=models_used,
        errors=errors,
        total_latency_ms=total_latency_ms,
    )

    _emit(
        "node_completed",
        {
            "node": "synthesize_report",
            "latency_ms": latency_ms,
            "risk_score": risk_score,
            "merge_recommendation": recommendation,
        },
    )
    _emit("final_report", report.model_dump())

    return {
        "report": report,
        "node_latencies_ms": {"synthesize_report": latency_ms},
    }


def build_review_graph():
    """Construct and compile the parallel Fan-Out / Fan-In + Adversarial Critic StateGraph."""
    builder = StateGraph(ReviewState)

    builder.add_node("parse_diff", parse_diff_node)
    builder.add_node("security_agent", security_agent_node)
    builder.add_node("logic_bug_agent", logic_bug_agent_node)
    builder.add_node("performance_agent", performance_agent_node)
    builder.add_node("deduplicate_findings", deduplicate_findings_node)
    builder.add_node("adversarial_critic", adversarial_critic_node)
    builder.add_node("synthesize_report", synthesize_report_node)

    builder.add_edge(START, "parse_diff")
    # Parallel fan-out
    builder.add_edge("parse_diff", "security_agent")
    builder.add_edge("parse_diff", "logic_bug_agent")
    builder.add_edge("parse_diff", "performance_agent")
    # Fan-in join barrier
    builder.add_edge(
        ["security_agent", "logic_bug_agent", "performance_agent"],
        "deduplicate_findings",
    )
    builder.add_edge("deduplicate_findings", "adversarial_critic")
    builder.add_edge("adversarial_critic", "synthesize_report")
    builder.add_edge("synthesize_report", END)

    return builder.compile()


review_graph = build_review_graph()

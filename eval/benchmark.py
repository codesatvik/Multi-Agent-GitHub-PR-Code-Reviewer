"""Benchmark harness comparing Multi-Agent PR Review WITHOUT Critic vs WITH Adversarial Critic."""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import get_settings  # noqa: E402
from diff_parser import normalize_diff_path  # noqa: E402
from eval.dataset import EVAL_CASES, EvalCase, GroundTruthBug  # noqa: E402
from graph import review_graph  # noqa: E402
from schemas import EvaluatedFinding  # noqa: E402


@dataclass
class ModeMetrics:
    mode: str
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float
    p50_latency_ms: int
    p95_latency_ms: int
    latencies_ms: list[int]


def _file_matches(reported_file: str, expected_file: str) -> bool:
    r = normalize_diff_path(reported_file)
    e = normalize_diff_path(expected_file)
    return r == e or r.endswith(f"/{e}") or e.endswith(f"/{r}")


def _finding_matches_bug(finding: EvaluatedFinding, bug: GroundTruthBug) -> bool:
    if not _file_matches(finding.file, bug.file):
        return False
    # Allow ±3 line tolerance around ground-truth bug span
    if finding.line_end < (bug.line_min - 3) or finding.line_start > (bug.line_max + 3):
        return False
    haystack = f"{finding.title} {finding.explanation} {finding.suggested_fix}".lower()
    if any(kw in haystack for kw in bug.keywords):
        return True
    return finding.agent == bug.expected_agent


def match_findings_to_ground_truth(
    findings: Sequence[EvaluatedFinding],
    expected_bugs: Sequence[GroundTruthBug],
) -> tuple[int, int, int]:
    """Return (tp, fp, fn) matching each ground-truth bug at most once."""
    matched_bug_ids: set[str] = set()
    tp = 0
    fp = 0

    for finding in findings:
        matched_bug: GroundTruthBug | None = None
        for bug in expected_bugs:
            if bug.bug_id in matched_bug_ids:
                continue
            if _finding_matches_bug(finding, bug):
                matched_bug = bug
                break
        if matched_bug is not None:
            matched_bug_ids.add(matched_bug.bug_id)
            tp += 1
        else:
            fp += 1

    fn = len(expected_bugs) - len(matched_bug_ids)
    return tp, fp, fn


def percentile_ms(values: Sequence[int], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return int(ordered[idx])


async def run_mode(cases: Sequence[EvalCase], enable_critic: bool) -> tuple[ModeMetrics, list[dict]]:
    mode_label = "With Adversarial Critic" if enable_critic else "Without Critic"
    total_tp = 0
    total_fp = 0
    total_fn = 0
    latencies: list[int] = []
    per_case_records: list[dict] = []

    for case in cases:
        t0 = time.perf_counter()
        final_state = await review_graph.ainvoke(
            {
                "raw_diff": case.raw_diff,
                "pr_title": case.title,
                "enable_critic": enable_critic,
                "raw_findings": [],
                "node_latencies_ms": {},
                "models_used": {},
                "errors": [],
            }
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        latencies.append(elapsed_ms)

        report = final_state["report"]
        verified = report.verified_findings if report else []
        rejected = report.rejected_findings if report else []
        tp, fp, fn = match_findings_to_ground_truth(verified, case.expected_bugs)
        total_tp += tp
        total_fp += fp
        total_fn += fn

        per_case_records.append(
            {
                "case_id": case.id,
                "title": case.title,
                "expected_bugs": len(case.expected_bugs),
                "verified_count": len(verified),
                "rejected_count": len(rejected),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "latency_ms": elapsed_ms,
                "merge_recommendation": report.merge_recommendation if report else "N/A",
            }
        )
        print(
            f"  [{mode_label}] {case.id:<26} "
            f"TP={tp} FP={fp} FN={fn} | verified={len(verified)} rejected={len(rejected)} | {elapsed_ms} ms"
        )

    precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) > 0 else 1.0
    recall = total_tp / (total_tp + total_fn) if (total_tp + total_fn) > 0 else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    metrics = ModeMetrics(
        mode=mode_label,
        true_positives=total_tp,
        false_positives=total_fp,
        false_negatives=total_fn,
        precision=round(precision * 100, 1),
        recall=round(recall * 100, 1),
        f1=round(f1 * 100, 1),
        p50_latency_ms=percentile_ms(latencies, 50),
        p95_latency_ms=percentile_ms(latencies, 95),
        latencies_ms=latencies,
    )
    return metrics, per_case_records


async def main() -> None:
    settings = get_settings()
    if not settings.has_any_llm_key():
        print(
            "ERROR: No LLM API key found in host environment or optional .env.\n"
            "Set GEMINI_API_KEY (or GROQ_API_KEY) and re-run: backend\\.venv\\Scripts\\python.exe eval\\benchmark.py"
        )
        sys.exit(1)

    print(
        f"Running SentinelPR Benchmark on {len(EVAL_CASES)} ground-truth diffs "
        f"(provider={settings.llm_provider}, primary={settings.gemini_model})...\n"
    )

    baseline_metrics, baseline_cases = await run_mode(EVAL_CASES, enable_critic=False)
    print()
    critic_metrics, critic_cases = await run_mode(EVAL_CASES, enable_critic=True)

    if baseline_metrics.false_positives > 0:
        fp_reduction = round(
            (baseline_metrics.false_positives - critic_metrics.false_positives)
            / baseline_metrics.false_positives
            * 100.0,
            1,
        )
        fp_reduction_str = f"{fp_reduction:.1f}%"
    else:
        fp_reduction = 0.0
        fp_reduction_str = "N/A (0 baseline FP)"

    markdown_table = "\n".join(
        [
            "| Pipeline Mode | TP | FP | FN | Precision | Recall | F1 | p50 Latency | p95 Latency |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
            (
                f"| **Without Critic** | {baseline_metrics.true_positives} | {baseline_metrics.false_positives} | "
                f"{baseline_metrics.false_negatives} | {baseline_metrics.precision:.1f}% | "
                f"{baseline_metrics.recall:.1f}% | {baseline_metrics.f1:.1f}% | "
                f"{baseline_metrics.p50_latency_ms} ms | {baseline_metrics.p95_latency_ms} ms |"
            ),
            (
                f"| **With Adversarial Critic** | {critic_metrics.true_positives} | {critic_metrics.false_positives} | "
                f"{critic_metrics.false_negatives} | {critic_metrics.precision:.1f}% | "
                f"{critic_metrics.recall:.1f}% | {critic_metrics.f1:.1f}% | "
                f"{critic_metrics.p50_latency_ms} ms | {critic_metrics.p95_latency_ms} ms |"
            ),
        ]
    )

    print("\n=== Benchmark Summary ===")
    print(markdown_table)
    print(f"\nFalse-Positive Reduction: {fp_reduction_str}")

    out_path = ROOT_DIR / "eval" / "benchmark_results.json"
    out_payload = {
        "model": settings.gemini_model if settings.llm_provider == "gemini" else settings.groq_model,
        "cases_count": len(EVAL_CASES),
        "fp_reduction_pct": fp_reduction_str,
        "without_critic": asdict(baseline_metrics),
        "with_critic": asdict(critic_metrics),
        "per_case_without_critic": baseline_cases,
        "per_case_with_critic": critic_cases,
    }
    out_path.write_text(json.dumps(out_payload, indent=2), encoding="utf-8")
    print(f"Saved detailed results to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())

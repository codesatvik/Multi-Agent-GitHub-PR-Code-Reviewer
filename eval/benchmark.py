"""v2 3-Way Ablation Benchmark: Without Critic vs Same-Model Critic (v1) vs Cross-Model + Static AST + Context Critic (v2)."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from dataclasses import asdict, dataclass
import json
import math
import sys
import time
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
from schemas import EvaluatedFinding, ReviewMode  # noqa: E402


@dataclass
class ModeMetrics:
    mode: str
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float
    avg_cost_usd: float
    p50_latency_ms: int
    p95_latency_ms: int
    rejection_categories: dict[str, int]
    latencies_ms: list[int]


def _file_matches(reported_file: str, expected_file: str) -> bool:
    r = normalize_diff_path(reported_file)
    e = normalize_diff_path(expected_file)
    return r == e or r.endswith(f"/{e}") or e.endswith(f"/{r}")


def _finding_matches_bug(finding: EvaluatedFinding, bug: GroundTruthBug) -> bool:
    if not _file_matches(finding.file, bug.file):
        return False
    if finding.line_end < (bug.line_min - 4) or finding.line_start > (bug.line_max + 4):
        return False
    haystack = f"{finding.title} {finding.explanation} {finding.suggested_fix} {finding.evidence_trace}".lower()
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


async def run_mode(
    cases: Sequence[EvalCase],
    *,
    mode_label: str,
    enable_critic: bool,
    enable_static: bool,
    enable_full_context: bool,
    review_mode: ReviewMode,
    pace_seconds: float = 0.6,
) -> tuple[ModeMetrics, list[dict]]:
    total_tp = 0
    total_fp = 0
    total_fn = 0
    total_cost = 0.0
    latencies: list[int] = []
    rej_counter: Counter[str] = Counter()
    per_case_records: list[dict] = []

    for idx, case in enumerate(cases):
        if idx > 0 and pace_seconds > 0:
            await asyncio.sleep(pace_seconds)
        t0 = time.perf_counter()
        final_state = await review_graph.ainvoke(
            {
                "raw_diff": case.raw_diff,
                "pr_title": case.title,
                "repo_key": f"eval/{case.id}",
                "full_file_snippets": dict(case.full_file_context) if enable_full_context else {},
                "review_mode": review_mode,
                "enable_critic": enable_critic,
                "enable_static": enable_static,
                "enable_memory": False,
                "enable_full_context": enable_full_context,
                "persist_report": False,
                "raw_findings": [],
                "node_latencies_ms": {},
                "models_used": {},
                "token_usage_acc": {"input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0},
                "errors": [],
            }
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        latencies.append(elapsed_ms)

        report = final_state["report"]
        verified = report.verified_findings if report else []
        rejected = report.rejected_findings if report else []
        for r in rejected:
            rej_counter[r.rejection_category] += 1

        cost = report.token_usage.estimated_cost_usd if report else 0.0
        total_cost += cost

        tp, fp, fn = match_findings_to_ground_truth(verified, case.expected_bugs)
        total_tp += tp
        total_fp += fp
        total_fn += fn

        per_case_records.append(
            {
                "case_id": case.id,
                "suite": case.suite,
                "title": case.title,
                "expected_bugs": len(case.expected_bugs),
                "verified_count": len(verified),
                "rejected_count": len(rejected),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "cost_usd": round(cost, 6),
                "latency_ms": elapsed_ms,
                "merge_recommendation": report.merge_recommendation if report else "N/A",
            }
        )
        print(
            f"  [{mode_label:<28}] {case.id:<30} "
            f"TP={tp} FP={fp} FN={fn} | ver={len(verified)} rej={len(rejected)} | {elapsed_ms} ms",
            flush=True,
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
        avg_cost_usd=round(total_cost / max(1, len(cases)), 5),
        p50_latency_ms=percentile_ms(latencies, 50),
        p95_latency_ms=percentile_ms(latencies, 95),
        rejection_categories=dict(rej_counter),
        latencies_ms=latencies,
    )
    return metrics, per_case_records


async def main() -> None:
    parser = argparse.ArgumentParser(description="SentinelPR v2 3-Way Ablation Benchmark")
    parser.add_argument(
        "--suite",
        choices=("all", "core", "context", "oss"),
        default="all",
        help="Which subset of the 15 ground-truth PR diffs to run (default: all)",
    )
    parser.add_argument("--pace", type=float, default=0.8, help="Delay between PR runs (seconds)")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.has_any_llm_key():
        print(
            "ERROR: No LLM API key found in host environment or optional .env.\n"
            "Set GEMINI_API_KEY / GROQ_API_KEY and re-run."
        )
        sys.exit(1)

    cases = (
        EVAL_CASES
        if args.suite == "all"
        else [c for c in EVAL_CASES if c.suite == args.suite]
    )
    total_bugs = sum(len(c.expected_bugs) for c in cases)
    print(
        f"Running SentinelPR v2 3-Way Ablation on {len(cases)} ground-truth diffs "
        f"({total_bugs} planted bugs, {sum(1 for c in cases if not c.expected_bugs)} clean decoys)...\n"
    )

    m_no_critic, r_no_critic = await run_mode(
        cases,
        mode_label="Without Critic (LLM only)",
        enable_critic=False,
        enable_static=False,
        enable_full_context=False,
        review_mode="same_model",
        pace_seconds=args.pace,
    )
    print()
    m_v1_same, r_v1_same = await run_mode(
        cases,
        mode_label="Same-Model Critic (v1)",
        enable_critic=True,
        enable_static=False,
        enable_full_context=False,
        review_mode="same_model",
        pace_seconds=args.pace,
    )
    print()
    m_v2_cross, r_v2_cross = await run_mode(
        cases,
        mode_label="Cross-Model + AST + Ctx (v2)",
        enable_critic=True,
        enable_static=True,
        enable_full_context=True,
        review_mode="cross_model",
        pace_seconds=args.pace,
    )

    def fp_red(base_fp: int, cur_fp: int) -> str:
        if base_fp <= 0:
            return "N/A"
        return f"{((base_fp - cur_fp) / base_fp) * 100.0:.1f}%"

    rows = [
        "| Pipeline Mode | TP | FP | FN | Precision | Recall | F1 | FP Red. | Avg Cost/PR | p50 | p95 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for m in (m_no_critic, m_v1_same, m_v2_cross):
        red = "—" if m is m_no_critic else fp_red(m_no_critic.false_positives, m.false_positives)
        rows.append(
            f"| **{m.mode}** | {m.true_positives} | {m.false_positives} | {m.false_negatives} | "
            f"{m.precision:.1f}% | {m.recall:.1f}% | {m.f1:.1f}% | {red} | "
            f"${m.avg_cost_usd:.5f} | {m.p50_latency_ms} ms | {m.p95_latency_ms} ms |"
        )

    print("\n=== v2 Benchmark Summary ===")
    print("\n".join(rows))
    print("\nv2 Rejection Categories:", m_v2_cross.rejection_categories)

    out_path = ROOT_DIR / "eval" / "benchmark_results_v2.json"
    out_payload = {
        "suite": args.suite,
        "cases_count": len(cases),
        "planted_bugs_count": total_bugs,
        "fp_reduction_v1_vs_baseline": fp_red(m_no_critic.false_positives, m_v1_same.false_positives),
        "fp_reduction_v2_vs_baseline": fp_red(m_no_critic.false_positives, m_v2_cross.false_positives),
        "without_critic": asdict(m_no_critic),
        "same_model_v1": asdict(m_v1_same),
        "cross_model_v2": asdict(m_v2_cross),
        "per_case_without_critic": r_no_critic,
        "per_case_same_model_v1": r_v1_same,
        "per_case_cross_model_v2": r_v2_cross,
    }
    out_path.write_text(json.dumps(out_payload, indent=2), encoding="utf-8")
    print(f"Saved detailed v2 results to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())

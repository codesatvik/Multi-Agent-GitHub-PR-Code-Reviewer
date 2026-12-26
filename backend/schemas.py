"""Strict Pydantic v2 schemas for diffs, agent findings, critic verdicts, and reports."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

Severity = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
AgentName = Literal["security_agent", "logic_bug_agent", "performance_agent"]
CriticVerdict = Literal["APPROVE", "REJECT"]
MergeRecommendation = Literal["APPROVE", "REQUEST_CHANGES", "BLOCK"]


class DiffLine(BaseModel):
    line_type: Literal["context", "add", "remove"]
    old_line_no: int | None = None
    new_line_no: int | None = None
    content: str


class DiffHunk(BaseModel):
    header: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[DiffLine]


class ParsedFileDiff(BaseModel):
    path: str
    old_path: str | None = None
    language: str = "text"
    additions: int = 0
    deletions: int = 0
    hunks: list[DiffHunk] = Field(default_factory=list)
    annotated_diff: str = ""


class RawFindingInput(BaseModel):
    """Structured finding emitted directly by a specialist LLM agent."""

    file: str = Field(description="Exact relative file path from the diff header (e.g. src/routes/checkout.js).")
    line_start: int = Field(ge=1, description="Starting new-file line number from the [L<n>] markers in the diff.")
    line_end: int = Field(ge=1, description="Ending new-file line number (must be >= line_start).")
    severity: Severity = Field(description="Impact severity: CRITICAL, HIGH, MEDIUM, or LOW.")
    title: str = Field(min_length=3, max_length=140, description="Short, specific title of the defect.")
    explanation: str = Field(min_length=10, description="Concrete technical explanation grounded in the diff lines.")
    suggested_fix: str = Field(min_length=5, description="Actionable fix explanation or code recommendation.")
    before_code: str = Field(default="", description="Exact problematic code snippet from the diff.")
    after_code: str = Field(default="", description="Exact fixed replacement code snippet.")

    @model_validator(mode="after")
    def ensure_valid_line_range(self) -> "RawFindingInput":
        if self.line_end < self.line_start:
            self.line_end = self.line_start
        return self


class AgentFindingsOutput(BaseModel):
    """Wrapper schema returned by each specialist agent LLM call."""

    findings: list[RawFindingInput] = Field(
        default_factory=list,
        description="List of verified, concrete defects found in the changed diff hunks. Return [] if none exist.",
    )


class Finding(BaseModel):
    """Normalized finding stamped with deterministic ID and originating agent."""

    id: str
    agent: AgentName
    file: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    severity: Severity
    title: str
    explanation: str
    suggested_fix: str
    before_code: str = ""
    after_code: str = ""


class CriticDecisionItem(BaseModel):
    """Adversarial Critic verdict for a single candidate finding."""

    finding_id: str = Field(description="Exact finding id from the candidate list (e.g. sec-1, log-1, perf-1).")
    verdict: CriticVerdict = Field(description="APPROVE only if concrete and unmitigated in the diff; otherwise REJECT.")
    confidence: int = Field(ge=0, le=100, description="Confidence score 0-100. Must be >= 70 for APPROVE.")
    critic_reasoning: str = Field(
        min_length=10,
        description="Specific evidence-based reasoning explaining why this finding was verified or disproven.",
    )


class CriticBatchOutput(BaseModel):
    """Structured batch verdict returned by the Adversarial Critic LLM."""

    decisions: list[CriticDecisionItem] = Field(
        default_factory=list,
        description="One decision entry for every candidate finding_id.",
    )


class EvaluatedFinding(Finding):
    """Finding enriched with Adversarial Critic verdict, confidence, and reasoning."""

    verdict: CriticVerdict
    confidence: int = Field(ge=0, le=100)
    critic_reasoning: str


class FunnelStats(BaseModel):
    raw_findings_count: int = 0
    deduplicated_count: int = 0
    rejected_count: int = 0
    verified_count: int = 0


class ReviewReport(BaseModel):
    """Final synthesized PR review report."""

    pr_title: str
    pr_source: str
    pr_number: int | None = None
    branch_name: str = "feat/pr-review"
    base_branch: str = "main"
    commit_sha: str = "HEAD"
    total_additions: int = 0
    total_deletions: int = 0
    risk_score: int = Field(ge=0, le=100)
    merge_recommendation: MergeRecommendation
    summary: str
    funnel: FunnelStats
    verified_findings: list[EvaluatedFinding] = Field(default_factory=list)
    rejected_findings: list[EvaluatedFinding] = Field(default_factory=list)
    files: list[ParsedFileDiff] = Field(default_factory=list)
    skipped_files: list[str] = Field(default_factory=list)
    truncated: bool = False
    node_latencies_ms: dict[str, int] = Field(default_factory=dict)
    models_used: dict[str, str] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    total_latency_ms: int = 0


class ReviewRequest(BaseModel):
    """Request payload for /review/stream and /review."""

    pr_url: str | None = None
    raw_diff: str | None = None
    sample_id: str | None = None
    pr_title: str | None = None
    enable_critic: bool = True


class SamplePR(BaseModel):
    """Built-in sample PR metadata and unified diff."""

    id: str
    pr_number: int
    branch_name: str
    base_branch: str = "main"
    commit_sha: str
    title: str
    subtitle: str
    category_tags: list[str]
    expected_highlights: str
    diff_preview_files: list[str]
    raw_diff: str

"""Strict Pydantic v2 schemas for v2 diffs, AST/LLM findings, critic categories, memory RAG, and reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Severity = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
AgentName = Literal[
    "security_agent",
    "logic_bug_agent",
    "performance_agent",
    "static_analyzer",
]
FindingSource = Literal["llm", "static"]
CriticVerdict = Literal["APPROVE", "REJECT"]
RejectionCategory = Literal[
    "VERIFIED",
    "HALLUCINATED_LINE",
    "MITIGATED_IN_CONTEXT",
    "NITPICK",
    "OUT_OF_DIFF",
    "DUPLICATE",
    "LEARNED_DISMISSAL",
    "LOW_CONFIDENCE",
]
MergeRecommendation = Literal["APPROVE", "REQUEST_CHANGES", "BLOCK"]
ReviewMode = Literal["cross_model", "same_model"]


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
    priority: int = 1


class RawFindingInput(BaseModel):
    """Structured finding emitted directly by a specialist LLM agent."""

    file: str = Field(description="Exact relative file path from the diff header (e.g. src/routes/checkout.js).")
    line_start: int = Field(ge=1, description="Starting new-file line number from the [L<n>] markers in the diff.")
    line_end: int = Field(ge=1, description="Ending new-file line number (must be >= line_start).")
    severity: Severity = Field(description="Impact severity: CRITICAL, HIGH, MEDIUM, or LOW.")
    title: str = Field(min_length=3, max_length=140, description="Short, specific title of the defect.")
    explanation: str = Field(min_length=10, description="Concrete technical explanation grounded in the diff lines.")
    evidence_trace: str = Field(
        default="",
        description="Concrete exploit or failure trace (e.g. 'req.body.couponCode -> L23 findOne -> operator injection').",
    )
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
    """Normalized finding stamped with deterministic ID, originating agent, and source."""

    id: str
    agent: AgentName
    source: FindingSource = "llm"
    file: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    severity: Severity
    title: str
    explanation: str
    evidence_trace: str = ""
    suggested_fix: str
    before_code: str = ""
    after_code: str = ""


class CriticDecisionItem(BaseModel):
    """Adversarial Critic verdict for a single candidate finding."""

    finding_id: str = Field(description="Exact finding id from the candidate list (e.g. sec-1, log-1, ast-1).")
    verdict: CriticVerdict = Field(description="APPROVE only if concrete and unmitigated in the diff; otherwise REJECT.")
    confidence: int = Field(ge=0, le=100, description="Confidence score 0-100. Must be >= 70 for APPROVE.")
    rejection_category: RejectionCategory = Field(
        default="VERIFIED",
        description=(
            "Use 'VERIFIED' if APPROVED; otherwise classify as one of: "
            "HALLUCINATED_LINE, MITIGATED_IN_CONTEXT, NITPICK, OUT_OF_DIFF, "
            "DUPLICATE, LEARNED_DISMISSAL, LOW_CONFIDENCE."
        ),
    )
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
    """Finding enriched with Adversarial Critic verdict, category, confidence, and reasoning."""

    verdict: CriticVerdict
    confidence: int = Field(ge=0, le=100)
    rejection_category: RejectionCategory = "VERIFIED"
    critic_reasoning: str


class FunnelStats(BaseModel):
    raw_findings_count: int = 0
    static_findings_count: int = 0
    deduplicated_count: int = 0
    rejected_count: int = 0
    verified_count: int = 0


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class MemoryHit(BaseModel):
    """Past team-dismissed false positive retrieved via MongoDB AI vector similarity."""

    pattern_id: str
    repo_key: str
    file: str
    title: str
    reason: str
    similarity: float = Field(ge=0.0, le=1.0)


class ReviewReport(BaseModel):
    """Final synthesized PR review report persisted in MongoDB Atlas."""

    review_id: str = ""
    created_at: str = ""
    pr_title: str
    pr_source: str
    repo_key: str = "local/custom"
    pr_html_url: str | None = None
    pr_number: int | None = None
    branch_name: str = "feat/pr-review"
    base_branch: str = "main"
    commit_sha: str = "HEAD"
    total_additions: int = 0
    total_deletions: int = 0
    review_mode: ReviewMode = "cross_model"
    risk_score: int = Field(ge=0, le=100)
    merge_recommendation: MergeRecommendation
    summary: str
    funnel: FunnelStats
    verified_findings: list[EvaluatedFinding] = Field(default_factory=list)
    rejected_findings: list[EvaluatedFinding] = Field(default_factory=list)
    files: list[ParsedFileDiff] = Field(default_factory=list)
    skipped_files: list[str] = Field(default_factory=list)
    truncated: bool = False
    full_file_context_files: list[str] = Field(default_factory=list)
    memory_hits_used: list[MemoryHit] = Field(default_factory=list)
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    persisted_to: Literal["mongodb", "local", "none"] = "none"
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
    repo_key: str | None = None
    full_file_context: dict[str, str] | None = None
    review_mode: ReviewMode | None = None
    enable_critic: bool = True
    enable_static: bool = True
    enable_memory: bool = True
    enable_full_context: bool = True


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


class ReviewSummaryItem(BaseModel):
    """Compact summary item for Review History drawer (GET /reviews)."""

    review_id: str
    created_at: str
    pr_title: str
    repo_key: str
    pr_number: int | None = None
    risk_score: int
    merge_recommendation: MergeRecommendation
    verified_count: int
    rejected_count: int
    review_mode: ReviewMode
    estimated_cost_usd: float = 0.0
    total_latency_ms: int = 0
    persisted_to: Literal["mongodb", "local", "none"] = "none"


class FeedbackRequest(BaseModel):
    """Developer feedback action on an inline review thread."""

    finding_id: str
    action: Literal["helpful", "dismissed"]
    reason: str = ""


class FeedbackResponse(BaseModel):
    status: str
    stored_in: Literal["mongodb", "local"]
    embedded_with: str | None = None
    pattern_id: str | None = None


class RealPRItem(BaseModel):
    """Real public GitHub Pull Request item returned by GET /real-prs."""

    repo: str
    number: int
    title: str
    url: str
    author: str
    branch: str
    base_branch: str
    updated_at: str
    labels: list[str] = Field(default_factory=list)


class PublishGitHubRequest(BaseModel):
    """Publish verified review findings to a GitHub PR (dry_run=True by default)."""

    dry_run: bool = True
    event: Literal["COMMENT", "REQUEST_CHANGES"] | None = None


class PublishGitHubResponse(BaseModel):
    dry_run: bool
    posted: bool
    pr_url: str
    review_url: str | None = None
    event: str
    comments_count: int
    payload_preview: dict[str, Any]

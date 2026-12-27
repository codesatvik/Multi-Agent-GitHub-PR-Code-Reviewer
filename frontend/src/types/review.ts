export type Severity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";

export type AgentName =
  | "security_agent"
  | "logic_bug_agent"
  | "performance_agent"
  | "static_analyzer";

export type FindingSource = "llm" | "static";

export type CriticVerdict = "APPROVE" | "REJECT";

export type RejectionCategory =
  | "VERIFIED"
  | "HALLUCINATED_LINE"
  | "MITIGATED_IN_CONTEXT"
  | "NITPICK"
  | "OUT_OF_DIFF"
  | "DUPLICATE"
  | "LEARNED_DISMISSAL"
  | "LOW_CONFIDENCE";

export type MergeRecommendation = "APPROVE" | "REQUEST_CHANGES" | "BLOCK";

export type ReviewMode = "cross_model" | "same_model";

export interface DiffLine {
  line_type: "context" | "add" | "remove";
  old_line_no: number | null;
  new_line_no: number | null;
  content: string;
}

export interface DiffHunk {
  header: string;
  old_start: number;
  old_count: number;
  new_start: number;
  new_count: number;
  lines: DiffLine[];
}

export interface ParsedFileDiff {
  path: string;
  old_path: string | null;
  language: string;
  additions: number;
  deletions: number;
  hunks: DiffHunk[];
  annotated_diff: string;
  priority: number;
}

export interface EvaluatedFinding {
  id: string;
  agent: AgentName;
  source: FindingSource;
  file: string;
  line_start: number;
  line_end: number;
  severity: Severity;
  title: string;
  explanation: string;
  evidence_trace: string;
  suggested_fix: string;
  before_code: string;
  after_code: string;
  verdict: CriticVerdict;
  confidence: number;
  rejection_category: RejectionCategory;
  critic_reasoning: string;
}

export interface FunnelStats {
  raw_findings_count: number;
  static_findings_count: number;
  deduplicated_count: number;
  rejected_count: number;
  verified_count: number;
}

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
}

export interface MemoryHit {
  pattern_id: string;
  repo_key: string;
  file: string;
  title: string;
  reason: string;
  similarity: number;
}

export interface ReviewReport {
  review_id: string;
  created_at: string;
  pr_title: string;
  pr_source: string;
  repo_key: string;
  pr_html_url: string | null;
  pr_number: number | null;
  branch_name: string;
  base_branch: string;
  commit_sha: string;
  total_additions: number;
  total_deletions: number;
  review_mode: ReviewMode;
  risk_score: number;
  merge_recommendation: MergeRecommendation;
  summary: string;
  funnel: FunnelStats;
  verified_findings: EvaluatedFinding[];
  rejected_findings: EvaluatedFinding[];
  files: ParsedFileDiff[];
  skipped_files: string[];
  truncated: boolean;
  full_file_context_files: string[];
  memory_hits_used: MemoryHit[];
  token_usage: TokenUsage;
  persisted_to: "mongodb" | "local" | "none";
  node_latencies_ms: Record<string, number>;
  models_used: Record<string, string>;
  errors: string[];
  total_latency_ms: number;
}

export interface SamplePR {
  id: string;
  pr_number: number;
  branch_name: string;
  base_branch: string;
  commit_sha: string;
  title: string;
  subtitle: string;
  category_tags: string[];
  expected_highlights: string;
  diff_preview_files: string[];
  raw_diff: string;
}

export interface RealPRItem {
  repo: string;
  number: number;
  title: string;
  url: string;
  author: string;
  branch: string;
  base_branch: string;
  updated_at: string;
  labels: string[];
}

export interface ReviewSummaryItem {
  review_id: string;
  created_at: string;
  pr_title: string;
  repo_key: string;
  pr_number: number | null;
  risk_score: number;
  merge_recommendation: MergeRecommendation;
  verified_count: number;
  rejected_count: number;
  review_mode: ReviewMode;
  estimated_cost_usd: number;
  total_latency_ms: number;
  persisted_to: "mongodb" | "local" | "none";
}

export interface FeedbackRequestPayload {
  finding_id: string;
  action: "helpful" | "dismissed";
  reason?: string;
}

export interface FeedbackResponse {
  status: string;
  stored_in: "mongodb" | "local";
  embedded_with: string | null;
  pattern_id: string | null;
}

export interface PublishGitHubRequestPayload {
  dry_run: boolean;
  event?: "COMMENT" | "REQUEST_CHANGES";
}

export interface GitHubReviewCommentPayload {
  path: string;
  line: number;
  side: string;
  body: string;
}

export interface PublishGitHubResponse {
  dry_run: boolean;
  posted: boolean;
  pr_url: string;
  review_url: string | null;
  event: string;
  comments_count: number;
  payload_preview: {
    event: string;
    body: string;
    comments: GitHubReviewCommentPayload[];
  };
}

export interface HealthStatus {
  status: string;
  version: string;
  llm_provider: string;
  review_mode: ReviewMode;
  primary_model: string;
  fallback_model: string;
  specialist_provider: string;
  critic_provider: string;
  has_gemini_key: boolean;
  has_groq_key: boolean;
  has_mongo_ai_key: boolean;
  voyage_model: string;
  mongodb_connected: boolean;
  mongodb_status: string;
  dismissed_patterns_count: number;
  has_github_token: boolean;
  curated_real_repos: string[];
}

export interface ReviewRequestPayload {
  pr_url?: string;
  raw_diff?: string;
  sample_id?: string;
  pr_title?: string;
  review_mode?: ReviewMode;
  enable_critic?: boolean;
  enable_static?: boolean;
  enable_memory?: boolean;
  enable_full_context?: boolean;
}

export type CheckNodeId =
  | "parse_diff"
  | "context_enrichment"
  | "static_analyzer"
  | "security_agent"
  | "logic_bug_agent"
  | "performance_agent"
  | "deduplicate_findings"
  | "adversarial_critic"
  | "synthesize_report";

export type CheckStatus = "idle" | "running" | "completed" | "error";

export interface CheckNodeState {
  id: CheckNodeId;
  checkName: string;
  description: string;
  parallel?: boolean;
  status: CheckStatus;
  latencyMs: number | null;
  detail: string | null;
  modelUsed: string | null;
  error: string | null;
}

export interface DiffParsedEvent {
  pr_title: string;
  pr_source: string;
  repo_key: string;
  pr_html_url: string | null;
  pr_number: number | null;
  branch_name: string;
  base_branch: string;
  commit_sha: string;
  review_mode: ReviewMode;
  total_additions: number;
  total_deletions: number;
  files: ParsedFileDiff[];
  skipped_files: string[];
  truncated: boolean;
}

export interface NodeStartedEvent {
  node: CheckNodeId;
  timestamp_ms?: number;
}

export interface NodeCompletedEvent {
  node: CheckNodeId;
  latency_ms: number;
  findings_count?: number;
  files_count?: number;
  skipped_count?: number;
  full_context_files?: string[];
  memory_patterns_indexed?: number;
  memory_hits_count?: number;
  raw_findings_count?: number;
  deduplicated_count?: number;
  model_used?: string;
  risk_score?: number;
  merge_recommendation?: MergeRecommendation;
  persisted_to?: "mongodb" | "local" | "none";
  token_usage?: TokenUsage;
  funnel?: FunnelStats;
}

export interface NodeErrorEvent {
  node: CheckNodeId;
  latency_ms: number;
  error: string;
  findings_count?: number;
  funnel?: FunnelStats;
}

export interface StreamErrorEvent {
  message: string;
}

export interface StreamDoneEvent {
  total_latency_ms: number;
}

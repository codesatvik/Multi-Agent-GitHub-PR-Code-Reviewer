export type Severity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";

export type AgentName =
  | "security_agent"
  | "logic_bug_agent"
  | "performance_agent";

export type CriticVerdict = "APPROVE" | "REJECT";

export type MergeRecommendation = "APPROVE" | "REQUEST_CHANGES" | "BLOCK";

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
}

export interface EvaluatedFinding {
  id: string;
  agent: AgentName;
  file: string;
  line_start: number;
  line_end: number;
  severity: Severity;
  title: string;
  explanation: string;
  suggested_fix: string;
  before_code: string;
  after_code: string;
  verdict: CriticVerdict;
  confidence: number;
  critic_reasoning: string;
}

export interface FunnelStats {
  raw_findings_count: number;
  deduplicated_count: number;
  rejected_count: number;
  verified_count: number;
}

export interface ReviewReport {
  pr_title: string;
  pr_source: string;
  pr_number: number | null;
  branch_name: string;
  base_branch: string;
  commit_sha: string;
  total_additions: number;
  total_deletions: number;
  risk_score: number;
  merge_recommendation: MergeRecommendation;
  summary: string;
  funnel: FunnelStats;
  verified_findings: EvaluatedFinding[];
  rejected_findings: EvaluatedFinding[];
  files: ParsedFileDiff[];
  skipped_files: string[];
  truncated: boolean;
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

export interface HealthStatus {
  status: string;
  llm_provider: string;
  primary_model: string;
  fallback_model: string;
  has_gemini_key: boolean;
  has_groq_key: boolean;
}

export interface ReviewRequestPayload {
  pr_url?: string;
  raw_diff?: string;
  sample_id?: string;
  pr_title?: string;
  enable_critic?: boolean;
}

export type CheckNodeId =
  | "parse_diff"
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
  pr_number: number | null;
  branch_name: string;
  base_branch: string;
  commit_sha: string;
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
  raw_findings_count?: number;
  deduplicated_count?: number;
  model_used?: string;
  risk_score?: number;
  merge_recommendation?: MergeRecommendation;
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

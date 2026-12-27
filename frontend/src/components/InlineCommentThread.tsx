import { useState } from "react";
import {
  Bug,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  Gauge,
  ShieldAlert,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { submitFeedback } from "../api/reviewClient";
import type {
  AgentName,
  EvaluatedFinding,
  FeedbackResponse,
  Severity,
} from "../types/review";

interface InlineCommentThreadProps {
  finding: EvaluatedFinding;
  reviewId: string | null;
}

const AGENT_META: Record<
  AgentName,
  { handle: string; label: string; Icon: typeof ShieldAlert }
> = {
  security_agent: {
    handle: "security-bot",
    label: "security",
    Icon: ShieldAlert,
  },
  logic_bug_agent: {
    handle: "logic-bot",
    label: "logic",
    Icon: Bug,
  },
  performance_agent: {
    handle: "perf-bot",
    label: "performance",
    Icon: Gauge,
  },
  static_analyzer: {
    handle: "static-ast",
    label: "ast-rule",
    Icon: Cpu,
  },
};

const SEVERITY_BADGE: Record<Severity, string> = {
  CRITICAL: "border-[#DA3633]/70 bg-[#DA3633]/20 text-[#F85149]",
  HIGH: "border-[#D29922]/70 bg-[#D29922]/20 text-[#E3B341]",
  MEDIUM: "border-[#D29922]/45 bg-[#D29922]/10 text-[#D29922]",
  LOW: "border-[#30363D] bg-[#21262D] text-[#C9D1D9]",
};

export function InlineCommentThread({
  finding,
  reviewId,
}: InlineCommentThreadProps) {
  const [showSuggestion, setShowSuggestion] = useState<boolean>(true);
  const [copied, setCopied] = useState<boolean>(false);

  // Team feedback -> MongoDB AI vector memory state
  const [showDismissForm, setShowDismissForm] = useState<boolean>(false);
  const [dismissReason, setDismissReason] = useState<string>("");
  const [submittingFb, setSubmittingFb] = useState<boolean>(false);
  const [feedbackState, setFeedbackState] = useState<{
    action: "helpful" | "dismissed";
    result: FeedbackResponse;
  } | null>(null);
  const [feedbackErr, setFeedbackErr] = useState<string | null>(null);

  const meta = AGENT_META[finding.agent];
  const AgentIcon = meta.Icon;

  const hasDiffPatch =
    finding.before_code.trim().length > 0 || finding.after_code.trim().length > 0;
  const copyPayload =
    finding.after_code.trim().length > 0
      ? finding.after_code
      : finding.suggested_fix;

  const handleCopyPatch = async () => {
    try {
      await navigator.clipboard.writeText(copyPayload);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable
    }
  };

  const handleFeedback = async (action: "helpful" | "dismissed", reason = "") => {
    if (!reviewId || submittingFb) return;
    setSubmittingFb(true);
    setFeedbackErr(null);
    try {
      const result = await submitFeedback(reviewId, {
        finding_id: finding.id,
        action,
        reason,
      });
      setFeedbackState({ action, result });
      setShowDismissForm(false);
    } catch (err: unknown) {
      setFeedbackErr(
        err instanceof Error ? err.message : "Failed to save feedback"
      );
    } finally {
      setSubmittingFb(false);
    }
  };

  const lineLabel =
    finding.line_start === finding.line_end
      ? `L${finding.line_start}`
      : `L${finding.line_start}–L${finding.line_end}`;

  return (
    <article
      id={`finding-${finding.id}`}
      className="my-2.5 overflow-hidden rounded-md border border-[#30363D] bg-[#161B22] font-sans"
    >
      {/* GitHub-style review comment header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#30363D] bg-[#1C2128] px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-[#E6EDF3]">
            <AgentIcon className="h-3.5 w-3.5 text-[#8B949E]" />
            {meta.handle}
          </span>
          <span className="rounded-full border border-[#30363D] bg-[#0D1117] px-1.5 py-0.2 font-mono text-[10px] text-[#8B949E]">
            {finding.source === "static" ? "AST / Static" : meta.label}
          </span>
          <span
            className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${SEVERITY_BADGE[finding.severity]}`}
          >
            {finding.severity}
          </span>
          <span className="font-mono text-[11px] text-[#8B949E]">
            commented on {lineLabel}
          </span>
        </div>

        <span className="inline-flex items-center gap-1 rounded border border-[#2EA043]/40 bg-[#238636]/15 px-2 py-0.5 font-mono text-[11px] text-[#3FB950]">
          <CheckCircle2 className="h-3 w-3" />
          Verified · {finding.confidence}%
        </span>
      </div>

      {/* Comment body */}
      <div className="space-y-3 p-3.5">
        <div>
          <h4 className="text-sm font-semibold text-[#E6EDF3]">{finding.title}</h4>
          <p className="mt-1 text-xs leading-relaxed text-[#C9D1D9]">
            {finding.explanation}
          </p>
        </div>

        {finding.evidence_trace && (
          <div className="rounded border border-[#30363D] bg-[#0D1117] px-3 py-1.5 font-mono text-[11px] text-[#C9D1D9]">
            <span className="text-[#8B949E]">trace: </span>
            {finding.evidence_trace}
          </div>
        )}

        <div className="rounded-r border-l-2 border-[#238636] bg-[#0D1117]/70 px-3 py-2 text-xs">
          <span className="font-mono text-[11px] font-medium text-[#3FB950]">
            adversarial-critic:
          </span>{" "}
          <span className="text-[#8B949E]">{finding.critic_reasoning}</span>
        </div>

        {/* GitHub-style Suggested Change diff block */}
        <div className="overflow-hidden rounded-md border border-[#30363D] bg-[#0D1117]">
          <div className="flex items-center justify-between border-b border-[#30363D] bg-[#161B22] px-3 py-1.5">
            <button
              type="button"
              onClick={() => setShowSuggestion((prev) => !prev)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[#C9D1D9] hover:text-[#E6EDF3]"
            >
              {showSuggestion ? (
                <ChevronDown className="h-3.5 w-3.5 text-[#8B949E]" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5 text-[#8B949E]" />
              )}
              Suggested change
            </button>

            <button
              type="button"
              onClick={handleCopyPatch}
              className="inline-flex items-center gap-1 rounded border border-[#30363D] bg-[#21262D] px-2 py-0.5 font-mono text-[11px] text-[#C9D1D9] hover:border-[#484F58] hover:text-[#E6EDF3]"
            >
              {copied ? (
                <>
                  <Check className="h-3 w-3 text-[#3FB950]" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3 text-[#8B949E]" />
                  Copy Patch
                </>
              )}
            </button>
          </div>

          {showSuggestion && (
            <div className="overflow-x-auto font-mono text-[12px] leading-[19px]">
              {hasDiffPatch ? (
                <div>
                  {finding.before_code
                    .split("\n")
                    .filter((l) => l.length > 0)
                    .map((line, idx) => (
                      <div
                        key={`b-${idx}`}
                        className="flex bg-[#DA3633]/15 px-3 py-0.5 text-[#E6EDF3]"
                      >
                        <span className="w-5 shrink-0 select-none text-[#F85149]">−</span>
                        <span className="whitespace-pre">{line}</span>
                      </div>
                    ))}
                  {finding.after_code
                    .split("\n")
                    .filter((l) => l.length > 0)
                    .map((line, idx) => (
                      <div
                        key={`a-${idx}`}
                        className="flex bg-[#238636]/15 px-3 py-0.5 text-[#E6EDF3]"
                      >
                        <span className="w-5 shrink-0 select-none text-[#3FB950]">+</span>
                        <span className="whitespace-pre">{line}</span>
                      </div>
                    ))}
                </div>
              ) : (
                <pre className="whitespace-pre-wrap p-3 text-xs text-[#C9D1D9]">
                  {finding.suggested_fix}
                </pre>
              )}

              {hasDiffPatch && finding.suggested_fix && (
                <div className="border-t border-[#21262D] bg-[#161B22]/60 px-3 py-2 font-sans text-[11px] text-[#8B949E]">
                  {finding.suggested_fix}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Team Feedback Loop -> MongoDB Atlas AI Vector Memory */}
        {reviewId && (
          <div className="border-t border-[#21262D] pt-2.5">
            {feedbackState ? (
              <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]">
                <span
                  className={
                    feedbackState.action === "helpful"
                      ? "text-[#3FB950]"
                      : "text-[#E3B341]"
                  }
                >
                  {feedbackState.action === "helpful"
                    ? `Marked helpful · stored in ${feedbackState.result.stored_in}`
                    : `Dismissed & embedded (${feedbackState.result.embedded_with ?? "vector"}) in ${feedbackState.result.stored_in} — Critic will suppress similar alerts`}
                </span>
              </div>
            ) : (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[10.5px] text-[#6E7681]">
                    Train Critic memory:
                  </span>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={submittingFb}
                      onClick={() => void handleFeedback("helpful")}
                      className="inline-flex items-center gap-1 rounded border border-[#30363D] bg-[#0D1117] px-2 py-1 font-mono text-[11px] text-[#C9D1D9] hover:border-[#2EA043]/60 hover:text-[#3FB950] disabled:opacity-50"
                    >
                      <ThumbsUp className="h-3 w-3" />
                      Helpful
                    </button>
                    <button
                      type="button"
                      disabled={submittingFb}
                      onClick={() => setShowDismissForm((prev) => !prev)}
                      className="inline-flex items-center gap-1 rounded border border-[#30363D] bg-[#0D1117] px-2 py-1 font-mono text-[11px] text-[#C9D1D9] hover:border-[#D29922]/60 hover:text-[#E3B341] disabled:opacity-50"
                    >
                      <ThumbsDown className="h-3 w-3" />
                      Dismiss false positive
                    </button>
                  </div>
                </div>

                {showDismissForm && (
                  <div className="flex flex-col gap-2 rounded border border-[#30363D] bg-[#0D1117] p-2.5 sm:flex-row">
                    <input
                      type="text"
                      value={dismissReason}
                      onChange={(e) => setDismissReason(e.target.value)}
                      placeholder="Why is this a false positive? (embedded in MongoDB memory)"
                      className="flex-1 rounded border border-[#30363D] bg-[#161B22] px-2.5 py-1 text-xs text-[#E6EDF3] placeholder-[#6E7681] focus:border-[#8B949E] focus:outline-none"
                    />
                    <button
                      type="button"
                      disabled={submittingFb}
                      onClick={() => void handleFeedback("dismissed", dismissReason)}
                      className="rounded border border-[#D29922]/60 bg-[#D29922]/15 px-3 py-1 font-mono text-[11px] font-medium text-[#E3B341] hover:bg-[#D29922]/25 disabled:opacity-50"
                    >
                      {submittingFb ? "Saving..." : "Save to Memory"}
                    </button>
                  </div>
                )}

                {feedbackErr && (
                  <div className="font-mono text-[11px] text-[#F85149]">
                    {feedbackErr}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </article>
  );
}

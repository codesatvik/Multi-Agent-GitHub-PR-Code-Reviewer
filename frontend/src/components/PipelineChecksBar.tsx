import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Loader2,
  XCircle,
} from "lucide-react";
import type {
  CheckNodeState,
  FunnelStats,
  MergeRecommendation,
} from "../types/review";

interface PipelineChecksBarProps {
  checks: CheckNodeState[];
  funnel: FunnelStats;
  isStreaming: boolean;
  totalLatencyMs: number | null;
  mergeRecommendation: MergeRecommendation | null;
}

export function PipelineChecksBar({
  checks,
  funnel,
  isStreaming,
  totalLatencyMs,
  mergeRecommendation,
}: PipelineChecksBarProps) {
  const [expanded, setExpanded] = useState<boolean>(true);

  const completedCount = checks.filter(
    (c) => c.status === "completed" || c.status === "error"
  ).length;
  const errorCount = checks.filter((c) => c.status === "error").length;
  const runningChecks = checks.filter((c) => c.status === "running");

  const headerIcon = isStreaming ? (
    <Loader2 className="h-4 w-4 animate-spin text-[#E3B341]" />
  ) : mergeRecommendation === "BLOCK" ? (
    <XCircle className="h-4 w-4 text-[#F85149]" />
  ) : mergeRecommendation === "REQUEST_CHANGES" || errorCount > 0 ? (
    <AlertTriangle className="h-4 w-4 text-[#E3B341]" />
  ) : completedCount === checks.length && completedCount > 0 ? (
    <CheckCircle2 className="h-4 w-4 text-[#3FB950]" />
  ) : (
    <Circle className="h-4 w-4 text-[#6E7681]" />
  );

  const summaryText = isStreaming
    ? runningChecks.length > 0
      ? `Running ${runningChecks.map((c) => c.checkName).join(", ")}...`
      : "Streaming pipeline checks..."
    : completedCount === checks.length
      ? `${completedCount}/${checks.length} checks completed${totalLatencyMs !== null ? ` in ${totalLatencyMs.toLocaleString()} ms` : ""}`
      : "Ready to execute multi-agent review checks";

  return (
    <section className="overflow-hidden rounded-md border border-[#30363D] bg-[#161B22]">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          className="flex items-center gap-2.5 text-left"
        >
          {expanded ? (
            <ChevronDown className="h-4 w-4 text-[#8B949E]" />
          ) : (
            <ChevronRight className="h-4 w-4 text-[#8B949E]" />
          )}
          {headerIcon}
          <div>
            <div className="text-xs font-semibold text-[#E6EDF3]">
              Multi-Agent CI Review Checks
            </div>
            <div className="font-mono text-[11px] text-[#8B949E]">
              {summaryText}
            </div>
          </div>
        </button>

        {/* Live Funnel Badge */}
        <div
          className="flex flex-wrap items-center gap-1.5 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1 font-mono text-[11px]"
          aria-label="Finding funnel counts"
        >
          <span className="text-[#C9D1D9]">
            <strong className="text-[#E6EDF3]">{funnel.raw_findings_count}</strong> Raw
          </span>
          <span className="text-[#6E7681]">→</span>
          <span className="text-[#E3B341]">
            <strong>{funnel.rejected_count}</strong> Rejected by Critic
          </span>
          <span className="text-[#6E7681]">→</span>
          <span className="text-[#3FB950]">
            <strong>{funnel.verified_count}</strong> Verified
          </span>
        </div>
      </div>

      {expanded && (
        <div className="divide-y divide-[#21262D] border-t border-[#30363D] bg-[#0D1117]/60">
          {checks.map((check) => {
            const rowIcon =
              check.status === "running" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[#E3B341]" />
              ) : check.status === "completed" ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-[#3FB950]" />
              ) : check.status === "error" ? (
                <AlertTriangle className="h-3.5 w-3.5 text-[#E3B341]" />
              ) : (
                <Circle className="h-3.5 w-3.5 text-[#484F58]" />
              );

            return (
              <div
                key={check.id}
                className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-xs"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="shrink-0">{rowIcon}</span>
                  <span className="font-mono font-medium text-[#E6EDF3]">
                    {check.checkName}
                  </span>
                  {check.parallel && (
                    <span className="rounded border border-[#30363D] bg-[#161B22] px-1.5 py-0.2 font-mono text-[10px] text-[#8B949E]">
                      parallel
                    </span>
                  )}
                  <span className="hidden truncate text-[#8B949E] sm:inline">
                    {check.error ? check.error : check.detail ?? check.description}
                  </span>
                </div>

                <div className="flex shrink-0 items-center gap-2.5 font-mono text-[11px]">
                  {check.modelUsed && (
                    <span className="hidden rounded border border-[#30363D] bg-[#161B22] px-1.5 py-0.5 text-[10px] text-[#8B949E] md:inline">
                      {check.modelUsed}
                    </span>
                  )}
                  <span className="w-16 text-right text-[#8B949E]">
                    {check.latencyMs !== null
                      ? `${check.latencyMs.toLocaleString()} ms`
                      : check.status === "running"
                        ? "..."
                        : "—"}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

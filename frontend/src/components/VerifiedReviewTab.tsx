import { useState } from "react";
import { CheckCircle2, Filter } from "lucide-react";
import type { EvaluatedFinding, ParsedFileDiff, Severity } from "../types/review";
import { UnifiedDiffViewer } from "./UnifiedDiffViewer";

interface VerifiedReviewTabProps {
  files: ParsedFileDiff[];
  verifiedFindings: EvaluatedFinding[];
  rejectedCount: number;
  summary: string | null;
  isStreaming: boolean;
}

type SeverityFilter = "ALL" | Severity;

const FILTER_OPTIONS: SeverityFilter[] = [
  "ALL",
  "CRITICAL",
  "HIGH",
  "MEDIUM",
  "LOW",
];

const SEVERITY_DOT: Record<Severity, string> = {
  CRITICAL: "bg-[#F85149]",
  HIGH: "bg-[#E3B341]",
  MEDIUM: "bg-[#D29922]",
  LOW: "bg-[#8B949E]",
};

export function VerifiedReviewTab({
  files,
  verifiedFindings,
  rejectedCount,
  summary,
  isStreaming,
}: VerifiedReviewTabProps) {
  const [severityFilter, setSeverityFilter] = useState<SeverityFilter>("ALL");

  const filteredFindings =
    severityFilter === "ALL"
      ? verifiedFindings
      : verifiedFindings.filter((f) => f.severity === severityFilter);

  const countFor = (sev: SeverityFilter): number =>
    sev === "ALL"
      ? verifiedFindings.length
      : verifiedFindings.filter((f) => f.severity === sev).length;

  const scrollToFinding = (id: string) => {
    const el = document.getElementById(`finding-${id}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  return (
    <div className="space-y-4">
      {/* Summary & Severity Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#30363D] bg-[#161B22] px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <Filter className="mr-1 h-3.5 w-3.5 text-[#8B949E]" />
          {FILTER_OPTIONS.map((opt) => {
            const active = severityFilter === opt;
            const count = countFor(opt);
            return (
              <button
                key={opt}
                type="button"
                onClick={() => setSeverityFilter(opt)}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                  active
                    ? "border-[#8B949E] bg-[#21262D] text-[#E6EDF3]"
                    : "border-[#30363D] bg-[#0D1117] text-[#8B949E] hover:text-[#E6EDF3]"
                }`}
              >
                <span>{opt}</span>
                <span className="text-[#6E7681]">{count}</span>
              </button>
            );
          })}
        </div>

        {summary && (
          <p className="text-xs text-[#8B949E]">{summary}</p>
        )}
      </div>

      {/* Clean approval banner when finished with 0 verified bugs */}
      {!isStreaming && summary !== null && verifiedFindings.length === 0 && (
        <div className="flex items-start gap-3 rounded-md border border-[#2EA043]/50 bg-[#238636]/12 px-4 py-3">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#3FB950]" />
          <div className="text-xs">
            <div className="font-semibold text-[#3FB950]">
              Approved — No verified defects found
            </div>
            <p className="mt-0.5 text-[#C9D1D9]">
              {rejectedCount > 0
                ? `Adversarial Critic dismissed ${rejectedCount} false-positive candidate(s). Inspect the Critic Rejections tab for full transparency.`
                : "All three parallel specialist agents confirmed the diff is clean."}
            </p>
          </div>
        </div>
      )}

      {/* Quick Jump-to-Thread Strip */}
      {filteredFindings.length > 0 && (
        <div className="rounded-md border border-[#30363D] bg-[#161B22] p-3">
          <div className="mb-2 font-mono text-[11px] uppercase tracking-wider text-[#8B949E]">
            Anchored Inline Review Threads ({filteredFindings.length}) — click to jump to line
          </div>
          <div className="flex flex-wrap gap-2">
            {filteredFindings.map((finding) => (
              <button
                key={finding.id}
                type="button"
                onClick={() => scrollToFinding(finding.id)}
                className="inline-flex max-w-full items-center gap-2 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1.5 text-left text-xs hover:border-[#484F58] hover:bg-[#1C2128]"
              >
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${SEVERITY_DOT[finding.severity]}`}
                />
                <span className="font-mono text-[11px] text-[#8B949E]">
                  L{finding.line_start}
                </span>
                <span className="truncate font-medium text-[#E6EDF3]">
                  {finding.title}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Real Unified Diff Viewer with Inline Review Threads */}
      <UnifiedDiffViewer files={files} findings={filteredFindings} />
    </div>
  );
}

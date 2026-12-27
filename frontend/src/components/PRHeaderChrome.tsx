import {
  Database,
  FileDiff,
  FileText,
  GitBranch,
  GitCommitHorizontal,
  GitPullRequest,
  Send,
} from "lucide-react";
import type { MergeRecommendation, ReviewMode, TokenUsage } from "../types/review";

interface PRHeaderChromeProps {
  title: string;
  prNumber: number | null;
  branchName: string;
  baseBranch: string;
  commitSha: string;
  fileCount: number;
  additions: number;
  deletions: number;
  riskScore: number | null;
  mergeRecommendation: MergeRecommendation | null;
  reviewMode: ReviewMode;
  skippedCount: number;
  truncated: boolean;
  tokenUsage: TokenUsage | null;
  fullContextCount: number;
  memoryHitsCount: number;
  persistedTo: "mongodb" | "local" | "none";
  canPublish: boolean;
  onOpenPublish: () => void;
}

function buildDiffStatBlocks(
  additions: number,
  deletions: number
): Array<"add" | "del" | "neutral"> {
  const total = additions + deletions;
  if (total === 0) {
    return ["neutral", "neutral", "neutral", "neutral", "neutral"];
  }
  const addBlocks = Math.min(5, Math.round((additions / total) * 5));
  const delBlocks = Math.min(
    5 - addBlocks,
    deletions > 0 ? Math.max(1, Math.round((deletions / total) * 5)) : 0
  );
  const adjustedAdd = addBlocks + delBlocks > 5 ? 5 - delBlocks : addBlocks;
  const blocks: Array<"add" | "del" | "neutral"> = [];
  for (let i = 0; i < adjustedAdd; i += 1) blocks.push("add");
  for (let i = 0; i < delBlocks; i += 1) blocks.push("del");
  while (blocks.length < 5) blocks.push("neutral");
  return blocks;
}

export function PRHeaderChrome({
  title,
  prNumber,
  branchName,
  baseBranch,
  commitSha,
  fileCount,
  additions,
  deletions,
  riskScore,
  mergeRecommendation,
  reviewMode,
  skippedCount,
  truncated,
  tokenUsage,
  fullContextCount,
  memoryHitsCount,
  persistedTo,
  canPublish,
  onOpenPublish,
}: PRHeaderChromeProps) {
  const statBlocks = buildDiffStatBlocks(additions, deletions);

  const recBadgeStyle: Record<MergeRecommendation, string> = {
    APPROVE: "border-[#2EA043]/60 bg-[#238636]/20 text-[#3FB950]",
    REQUEST_CHANGES: "border-[#D29922]/60 bg-[#D29922]/15 text-[#E3B341]",
    BLOCK: "border-[#DA3633]/60 bg-[#DA3633]/20 text-[#F85149]",
  };

  const riskBarColor =
    riskScore === null
      ? "bg-[#30363D]"
      : riskScore >= 70
        ? "bg-[#DA3633]"
        : riskScore >= 25
          ? "bg-[#D29922]"
          : "bg-[#238636]";

  return (
    <section className="rounded-md border border-[#30363D] bg-[#161B22] p-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0 space-y-2.5">
          <div className="flex flex-wrap items-baseline gap-2">
            <h1 className="text-lg font-semibold tracking-tight text-[#E6EDF3]">
              {title}
            </h1>
            {prNumber !== null && (
              <span className="font-mono text-base font-normal text-[#8B949E]">
                #{prNumber}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[#238636] px-2.5 py-0.5 font-medium text-white">
              <GitPullRequest className="h-3.5 w-3.5" />
              Open
            </span>

            <span className="inline-flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#0D1117] px-2 py-0.5 font-mono text-[11px] text-[#C9D1D9]">
              <GitBranch className="h-3 w-3 text-[#8B949E]" />
              <span>{branchName}</span>
              <span className="text-[#6E7681]">→</span>
              <span>{baseBranch}</span>
            </span>

            <span className="inline-flex items-center gap-1 rounded-md border border-[#30363D] bg-[#0D1117] px-2 py-0.5 font-mono text-[11px] text-[#8B949E]">
              <GitCommitHorizontal className="h-3.5 w-3.5 text-[#6E7681]" />
              {commitSha}
            </span>

            <span className="inline-flex items-center gap-1 font-mono text-[11px] text-[#8B949E]">
              <FileDiff className="h-3.5 w-3.5 text-[#6E7681]" />
              {fileCount} {fileCount === 1 ? "file" : "files"}
            </span>

            <span className="inline-flex items-center gap-1.5 font-mono text-[11px]">
              <span className="font-medium text-[#3FB950]">+{additions}</span>
              <span className="font-medium text-[#F85149]">−{deletions}</span>
              <span className="inline-flex items-center gap-0.5" aria-hidden="true">
                {statBlocks.map((kind, idx) => (
                  <span
                    key={idx}
                    className={`h-2 w-2 rounded-[1px] ${
                      kind === "add"
                        ? "bg-[#3FB950]"
                        : kind === "del"
                          ? "bg-[#F85149]"
                          : "bg-[#30363D]"
                    }`}
                  />
                ))}
              </span>
            </span>
          </div>

          {/* v2 Telemetry Metadata Row */}
          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10.5px] text-[#8B949E]">
            <span className="rounded border border-[#30363D] bg-[#0D1117] px-1.5 py-0.5">
              mode:{reviewMode}
            </span>

            {tokenUsage && tokenUsage.total_tokens > 0 && (
              <span className="rounded border border-[#30363D] bg-[#0D1117] px-1.5 py-0.5 text-[#C9D1D9]">
                {tokenUsage.total_tokens.toLocaleString()} tok · $
                {tokenUsage.estimated_cost_usd.toFixed(4)}
              </span>
            )}

            {fullContextCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded border border-[#30363D] bg-[#0D1117] px-1.5 py-0.5 text-[#3FB950]">
                <FileText className="h-3 w-3" />
                {fullContextCount} full-file context
              </span>
            )}

            {memoryHitsCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded border border-[#D29922]/50 bg-[#D29922]/10 px-1.5 py-0.5 text-[#E3B341]">
                <Database className="h-3 w-3" />
                {memoryHitsCount} memory RAG hit(s)
              </span>
            )}

            {persistedTo !== "none" && (
              <span className="inline-flex items-center gap-1 rounded border border-[#30363D] bg-[#0D1117] px-1.5 py-0.5">
                <Database className="h-3 w-3 text-[#3FB950]" />
                saved:{persistedTo}
              </span>
            )}

            {skippedCount > 0 && (
              <span className="rounded border border-[#30363D] bg-[#21262D] px-1.5 py-0.5">
                {skippedCount} skipped
              </span>
            )}
            {truncated && (
              <span className="rounded border border-[#D29922]/50 bg-[#D29922]/10 px-1.5 py-0.5 text-[#E3B341]">
                risk-ranked trim
              </span>
            )}
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2.5">
          {riskScore !== null && mergeRecommendation !== null && (
            <div className="flex items-center gap-3 rounded-md border border-[#30363D] bg-[#0D1117] px-3.5 py-2">
              <div className="w-24">
                <div className="flex items-center justify-between font-mono text-[11px]">
                  <span className="text-[#8B949E]">Risk</span>
                  <span className="font-semibold text-[#E6EDF3]">
                    {riskScore}/100
                  </span>
                </div>
                <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-[#21262D]">
                  <div
                    className={`h-full transition-all duration-300 ${riskBarColor}`}
                    style={{ width: `${riskScore}%` }}
                  />
                </div>
              </div>

              <div className="h-7 w-px bg-[#30363D]" />

              <span
                className={`rounded-md border px-2.5 py-1 font-mono text-xs font-semibold ${recBadgeStyle[mergeRecommendation]}`}
              >
                {mergeRecommendation}
              </span>
            </div>
          )}

          {canPublish && (
            <button
              type="button"
              onClick={onOpenPublish}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#21262D] px-3 py-2 text-xs font-medium text-[#E6EDF3] transition-colors hover:border-[#484F58] hover:bg-[#30363D]"
            >
              <Send className="h-3.5 w-3.5 text-[#3FB950]" />
              Publish Review
            </button>
          )}
        </div>
      </div>
    </section>
  );
}

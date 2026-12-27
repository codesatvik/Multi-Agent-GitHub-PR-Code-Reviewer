import { Clock, Database, History, Loader2, X } from "lucide-react";
import type { MergeRecommendation, ReviewSummaryItem } from "../types/review";

interface HistoryDrawerProps {
  open: boolean;
  items: ReviewSummaryItem[];
  loading: boolean;
  activeReviewId: string | null;
  onClose: () => void;
  onSelectReview: (reviewId: string) => void;
}

const REC_STYLE: Record<MergeRecommendation, string> = {
  APPROVE: "border-[#2EA043]/50 bg-[#238636]/15 text-[#3FB950]",
  REQUEST_CHANGES: "border-[#D29922]/50 bg-[#D29922]/15 text-[#E3B341]",
  BLOCK: "border-[#DA3633]/50 bg-[#DA3633]/15 text-[#F85149]",
};

function formatTime(iso: string): string {
  if (!iso) return "";
  try {
    const dt = new Date(iso);
    return dt.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso.slice(0, 16);
  }
}

export function HistoryDrawer({
  open,
  items,
  loading,
  activeReviewId,
  onClose,
  onSelectReview,
}: HistoryDrawerProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60">
      <div className="flex h-full w-full max-w-md flex-col border-l border-[#30363D] bg-[#161B22]">
        <div className="flex items-center justify-between border-b border-[#30363D] px-4 py-3">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-[#8B949E]" />
            <h2 className="text-sm font-semibold text-[#E6EDF3]">
              Review History
            </h2>
            <span className="rounded-full bg-[#21262D] px-2 py-0.5 font-mono text-[11px] text-[#8B949E]">
              {items.length}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-[#8B949E] hover:bg-[#21262D] hover:text-[#E6EDF3]"
            aria-label="Close review history"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 font-mono text-xs text-[#8B949E]">
              <Loader2 className="h-4 w-4 animate-spin text-[#E3B341]" />
              Loading persisted reviews...
            </div>
          ) : items.length === 0 ? (
            <div className="rounded-md border border-[#30363D] bg-[#0D1117] p-6 text-center text-xs text-[#8B949E]">
              No reviews persisted yet. Run any Sample PR or GitHub PR to save its full
              report to MongoDB Atlas.
            </div>
          ) : (
            <div className="space-y-2">
              {items.map((item) => {
                const isSelected = activeReviewId === item.review_id;
                return (
                  <button
                    key={item.review_id}
                    type="button"
                    onClick={() => onSelectReview(item.review_id)}
                    className={`w-full rounded-md border p-3 text-left transition-colors ${
                      isSelected
                        ? "border-[#8B949E] bg-[#21262D]"
                        : "border-[#30363D] bg-[#0D1117] hover:border-[#484F58] hover:bg-[#1C2128]"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="line-clamp-1 text-xs font-semibold text-[#E6EDF3]">
                        {item.pr_title}
                        {item.pr_number !== null ? ` #${item.pr_number}` : ""}
                      </span>
                      <span
                        className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${REC_STYLE[item.merge_recommendation]}`}
                      >
                        {item.merge_recommendation}
                      </span>
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-2 font-mono text-[10.5px] text-[#8B949E]">
                      <span>{item.repo_key}</span>
                      <span>·</span>
                      <span>Risk {item.risk_score}/100</span>
                      <span>·</span>
                      <span className="text-[#3FB950]">{item.verified_count} verified</span>
                      <span className="text-[#E3B341]">{item.rejected_count} dismissed</span>
                    </div>

                    <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-[#6E7681]">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        {formatTime(item.created_at)}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Database className="h-3 w-3" />
                        {item.persisted_to} · ${item.estimated_cost_usd.toFixed(4)}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

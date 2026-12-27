import { useState } from "react";
import { Ban, ChevronDown, ChevronRight, Scale } from "lucide-react";
import type {
  AgentName,
  EvaluatedFinding,
  RejectionCategory,
} from "../types/review";

interface CriticRejectionsTabProps {
  rejectedFindings: EvaluatedFinding[];
  isStreaming: boolean;
}

const AGENT_HANDLE: Record<AgentName, string> = {
  security_agent: "security-bot",
  logic_bug_agent: "logic-bot",
  performance_agent: "perf-bot",
  static_analyzer: "static-ast",
};

const REJECTION_CATEGORIES: Array<"ALL" | RejectionCategory> = [
  "ALL",
  "MITIGATED_IN_CONTEXT",
  "NITPICK",
  "HALLUCINATED_LINE",
  "LEARNED_DISMISSAL",
  "DUPLICATE",
  "OUT_OF_DIFF",
  "LOW_CONFIDENCE",
];

export function CriticRejectionsTab({
  rejectedFindings,
  isStreaming,
}: CriticRejectionsTabProps) {
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [categoryFilter, setCategoryFilter] = useState<"ALL" | RejectionCategory>(
    "ALL"
  );

  const visibleFindings =
    categoryFilter === "ALL"
      ? rejectedFindings
      : rejectedFindings.filter((item) => item.rejection_category === categoryFilter);

  const toggleItem = (id: string) => {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const allExpanded =
    visibleFindings.length > 0 &&
    visibleFindings.every((item) => Boolean(expandedIds[item.id]));

  const toggleAll = () => {
    if (allExpanded) {
      setExpandedIds({});
    } else {
      const next: Record<string, boolean> = {};
      for (const item of visibleFindings) {
        next[item.id] = true;
      }
      setExpandedIds(next);
    }
  };

  return (
    <div className="space-y-3">
      <div className="space-y-2.5 rounded-md border border-[#30363D] bg-[#161B22] px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs text-[#C9D1D9]">
            <Scale className="h-4 w-4 text-[#8B949E]" />
            <span>
              Dismissed Review Threads — false positives, mitigated patterns,
              historical MongoDB dismissals, or candidates below the{" "}
              <span className="font-mono text-[#E6EDF3]">70%</span> confidence gate.
            </span>
          </div>

          {visibleFindings.length > 0 && (
            <button
              type="button"
              onClick={toggleAll}
              className="rounded border border-[#30363D] bg-[#21262D] px-2.5 py-1 font-mono text-[11px] text-[#C9D1D9] hover:border-[#484F58] hover:text-[#E6EDF3]"
            >
              {allExpanded ? "Collapse all" : "Expand all"}
            </button>
          )}
        </div>

        {/* Typed rejection_category filter chips */}
        {rejectedFindings.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            {REJECTION_CATEGORIES.map((cat) => {
              const count =
                cat === "ALL"
                  ? rejectedFindings.length
                  : rejectedFindings.filter((f) => f.rejection_category === cat)
                      .length;
              if (cat !== "ALL" && count === 0) return null;
              const active = categoryFilter === cat;
              return (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setCategoryFilter(cat)}
                  className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[10.5px] transition-colors ${
                    active
                      ? "border-[#8B949E] bg-[#21262D] text-[#E6EDF3]"
                      : "border-[#30363D] bg-[#0D1117] text-[#8B949E] hover:text-[#E6EDF3]"
                  }`}
                >
                  <span>{cat}</span>
                  <span className="text-[#6E7681]">{count}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {visibleFindings.length === 0 ? (
        <div className="rounded-md border border-[#30363D] bg-[#161B22] p-8 text-center text-xs text-[#8B949E]">
          {isStreaming
            ? "Waiting for Adversarial Critic evaluation..."
            : "No candidate findings were dismissed by the Adversarial Critic on this PR."}
        </div>
      ) : (
        <div className="space-y-2">
          {visibleFindings.map((item) => {
            const isExpanded = Boolean(expandedIds[item.id]);
            const lineRef =
              item.line_start === item.line_end
                ? `L${item.line_start}`
                : `L${item.line_start}–L${item.line_end}`;

            return (
              <div
                key={item.id}
                className="overflow-hidden rounded-md border border-[#30363D] bg-[#161B22]"
              >
                <button
                  type="button"
                  onClick={() => toggleItem(item.id)}
                  className="flex w-full flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-left transition-colors hover:bg-[#1C2128]"
                >
                  <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs">
                    {isExpanded ? (
                      <ChevronDown className="h-4 w-4 shrink-0 text-[#8B949E]" />
                    ) : (
                      <ChevronRight className="h-4 w-4 shrink-0 text-[#8B949E]" />
                    )}
                    <Ban className="h-3.5 w-3.5 shrink-0 text-[#8B949E]" />
                    <span className="font-medium text-[#C9D1D9]">
                      Dismissed by{" "}
                      <span className="font-mono text-[#E6EDF3]">
                        adversarial-critic
                      </span>
                    </span>
                    <span className="rounded border border-[#D29922]/50 bg-[#D29922]/10 px-1.5 py-0.5 font-mono text-[10px] text-[#E3B341]">
                      {item.rejection_category}
                    </span>
                    <span className="font-mono text-[11px] text-[#8B949E]">
                      Confidence {item.confidence}%
                    </span>
                    <span className="rounded border border-[#30363D] bg-[#0D1117] px-1.5 py-0.5 font-mono text-[10px] text-[#8B949E]">
                      {AGENT_HANDLE[item.agent]}
                    </span>
                    <span className="truncate font-mono text-[11px] text-[#8B949E]">
                      {item.file}:{lineRef}
                    </span>
                  </div>

                  <span className="shrink-0 font-mono text-[11px] text-[#8B949E]">
                    {isExpanded ? "Hide reason" : "Show reason"}
                  </span>
                </button>

                {isExpanded && (
                  <div className="space-y-3 border-t border-[#30363D] bg-[#0D1117]/60 p-4">
                    <div className="rounded-r border-l-2 border-[#D29922] bg-[#161B22] px-3.5 py-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] font-semibold text-[#E3B341]">
                          {item.rejection_category} · CRITIC REASONING
                        </span>
                        <div className="flex items-center gap-2">
                          <div className="h-1.5 w-20 overflow-hidden rounded-full bg-[#21262D]">
                            <div
                              className="h-full bg-[#D29922]"
                              style={{ width: `${item.confidence}%` }}
                            />
                          </div>
                          <span className="font-mono text-[11px] text-[#E3B341]">
                            {item.confidence}%
                          </span>
                        </div>
                      </div>
                      <p className="mt-1.5 text-xs leading-relaxed text-[#E6EDF3]">
                        {item.critic_reasoning}
                      </p>
                    </div>

                    <div className="rounded-md border border-[#30363D] bg-[#161B22]/60 p-3">
                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-[#8B949E]">
                        <span>Original claim by {AGENT_HANDLE[item.agent]}</span>
                        <span>·</span>
                        <span className="rounded border border-[#30363D] bg-[#21262D] px-1.5 py-0.2 text-[10px] text-[#C9D1D9]">
                          {item.severity}
                        </span>
                      </div>
                      <h4 className="mt-1.5 text-xs font-semibold text-[#C9D1D9] line-through decoration-[#6E7681]">
                        {item.title}
                      </h4>
                      <p className="mt-1 text-xs leading-relaxed text-[#8B949E]">
                        {item.explanation}
                      </p>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

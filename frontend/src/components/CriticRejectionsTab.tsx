import { useState } from "react";
import { Ban, ChevronDown, ChevronRight, Scale } from "lucide-react";
import type { AgentName, EvaluatedFinding } from "../types/review";

interface CriticRejectionsTabProps {
  rejectedFindings: EvaluatedFinding[];
  isStreaming: boolean;
}

const AGENT_HANDLE: Record<AgentName, string> = {
  security_agent: "security-bot",
  logic_bug_agent: "logic-bot",
  performance_agent: "perf-bot",
};

export function CriticRejectionsTab({
  rejectedFindings,
  isStreaming,
}: CriticRejectionsTabProps) {
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  const toggleItem = (id: string) => {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const allExpanded =
    rejectedFindings.length > 0 &&
    rejectedFindings.every((item) => Boolean(expandedIds[item.id]));

  const toggleAll = () => {
    if (allExpanded) {
      setExpandedIds({});
    } else {
      const next: Record<string, boolean> = {};
      for (const item of rejectedFindings) {
        next[item.id] = true;
      }
      setExpandedIds(next);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#30363D] bg-[#161B22] px-4 py-2.5">
        <div className="flex items-center gap-2 text-xs text-[#C9D1D9]">
          <Scale className="h-4 w-4 text-[#8B949E]" />
          <span>
            Dismissed Review Threads — false positives, mitigated patterns, or
            candidates below the <span className="font-mono text-[#E6EDF3]">70%</span> confidence gate.
          </span>
        </div>

        {rejectedFindings.length > 0 && (
          <button
            type="button"
            onClick={toggleAll}
            className="rounded border border-[#30363D] bg-[#21262D] px-2.5 py-1 font-mono text-[11px] text-[#C9D1D9] hover:border-[#484F58] hover:text-[#E6EDF3]"
          >
            {allExpanded ? "Collapse all" : "Expand all"}
          </button>
        )}
      </div>

      {rejectedFindings.length === 0 ? (
        <div className="rounded-md border border-[#30363D] bg-[#161B22] p-8 text-center text-xs text-[#8B949E]">
          {isStreaming
            ? "Waiting for Adversarial Critic evaluation..."
            : "No candidate findings were dismissed by the Adversarial Critic on this PR."}
        </div>
      ) : (
        <div className="space-y-2">
          {rejectedFindings.map((item) => {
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
                {/* Collapsed GitHub "Resolved / Dismissed conversation" bar */}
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
                    <span className="text-[#6E7681]">·</span>
                    <span className="font-mono text-[11px] text-[#E3B341]">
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
                    {/* Critic Reasoning */}
                    <div className="rounded-r border-l-2 border-[#D29922] bg-[#161B22] px-3.5 py-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] font-semibold text-[#E3B341]">
                          CRITIC REJECTION REASONING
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

                    {/* Original Candidate Claim */}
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

import { Database, GitPullRequest, History, Layers } from "lucide-react";
import type { HealthStatus } from "../types/review";

interface HeaderProps {
  health: HealthStatus | null;
  healthError: string | null;
  historyCount: number;
  onOpenHistory: () => void;
}

export function Header({
  health,
  healthError,
  historyCount,
  onOpenHistory,
}: HeaderProps) {
  const isConnected = health !== null && health.status === "ok";
  const hasKey = isConnected && (health.has_gemini_key || health.has_groq_key);

  const apiDotClass = !isConnected
    ? "bg-[#DA3633]"
    : hasKey
      ? "bg-[#3FB950]"
      : "bg-[#D29922]";

  const mongoDotClass = health?.mongodb_connected ? "bg-[#3FB950]" : "bg-[#8B949E]";

  return (
    <header className="border-b border-[#30363D] bg-[#161B22]">
      <div className="mx-auto flex max-w-[1280px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-md border border-[#30363D] bg-[#0D1117]">
            <GitPullRequest className="h-4 w-4 text-[#3FB950]" />
          </div>
          <div className="flex items-center gap-1.5 font-mono text-sm">
            <span className="text-[#8B949E]">sentinel-pr</span>
            <span className="text-[#6E7681]">/</span>
            <span className="font-semibold text-[#E6EDF3]">pr-code-reviewer</span>
          </div>
          <span className="hidden rounded-full border border-[#30363D] bg-[#21262D] px-2 py-0.5 font-mono text-[11px] text-[#8B949E] sm:inline-block">
            v2.0
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {health && (
            <>
              <div
                className="hidden items-center gap-1.5 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1 font-mono text-[11px] text-[#C9D1D9] lg:flex"
                title="Cross-model routing splits parallel specialists and Adversarial Critic across providers"
              >
                <Layers className="h-3.5 w-3.5 text-[#8B949E]" />
                <span>
                  {health.specialist_provider} → {health.critic_provider}
                </span>
              </div>

              <div
                className="hidden items-center gap-1.5 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1 font-mono text-[11px] text-[#C9D1D9] md:flex"
                title={`MongoDB status: ${health.mongodb_status} · ${health.dismissed_patterns_count} dismissed patterns indexed (${health.voyage_model})`}
              >
                <span className={`h-2 w-2 rounded-full ${mongoDotClass}`} />
                <Database className="h-3 w-3 text-[#8B949E]" />
                <span>
                  {health.mongodb_connected ? "Atlas" : "Local"}
                  {health.has_mongo_ai_key ? ` · ${health.voyage_model}` : ""}
                </span>
              </div>
            </>
          )}

          <div
            className="flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1 font-mono text-[11px] text-[#C9D1D9]"
            title={healthError ?? "FastAPI SSE backend status"}
          >
            <span className={`h-2 w-2 rounded-full ${apiDotClass}`} />
            <span>
              {!isConnected
                ? healthError
                  ? "Offline"
                  : "Connecting..."
                : hasKey
                  ? "API Ready"
                  : "No LLM Key"}
            </span>
          </div>

          <button
            type="button"
            onClick={onOpenHistory}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#21262D] px-2.5 py-1 font-mono text-[11px] text-[#E6EDF3] transition-colors hover:border-[#484F58] hover:bg-[#30363D]/70"
          >
            <History className="h-3.5 w-3.5 text-[#8B949E]" />
            <span>History</span>
            <span className="rounded-full bg-[#0D1117] px-1.5 py-0.2 text-[10px] text-[#8B949E]">
              {historyCount}
            </span>
          </button>
        </div>
      </div>
    </header>
  );
}

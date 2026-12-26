import { GitPullRequest, Terminal } from "lucide-react";
import type { HealthStatus } from "../types/review";

interface HeaderProps {
  health: HealthStatus | null;
  healthError: string | null;
}

export function Header({ health, healthError }: HeaderProps) {
  const isConnected = health !== null && health.status === "ok";
  const hasKey = isConnected && (health.has_gemini_key || health.has_groq_key);

  const statusDotClass = !isConnected
    ? "bg-[#DA3633]"
    : hasKey
      ? "bg-[#3FB950]"
      : "bg-[#D29922]";

  const statusLabel = !isConnected
    ? healthError
      ? "Backend offline"
      : "Connecting..."
    : hasKey
      ? "API Ready"
      : "No LLM Key";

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
            adversarial-critic
          </span>
        </div>

        <div className="flex items-center gap-2.5 text-xs">
          {health && (
            <div className="flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1 font-mono text-[11px] text-[#C9D1D9]">
              <Terminal className="h-3.5 w-3.5 text-[#8B949E]" />
              <span>{health.primary_model}</span>
            </div>
          )}

          <div
            className="flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1 font-mono text-[11px] text-[#C9D1D9]"
            title={healthError ?? "FastAPI SSE backend status"}
          >
            <span className={`h-2 w-2 rounded-full ${statusDotClass}`} />
            <span>{statusLabel}</span>
          </div>
        </div>
      </div>
    </header>
  );
}

import { type FormEvent, useState } from "react";
import { Code2, FileCode2, Link2, Play, Square } from "lucide-react";
import type { ReviewRequestPayload, SamplePR } from "../types/review";

interface InputBarProps {
  samples: SamplePR[];
  activeSampleId: string | null;
  isStreaming: boolean;
  onStartReview: (payload: ReviewRequestPayload, sampleId: string | null) => void;
  onCancelReview: () => void;
}

type InputMode = "url" | "diff";

export function InputBar({
  samples,
  activeSampleId,
  isStreaming,
  onStartReview,
  onCancelReview,
}: InputBarProps) {
  const [mode, setMode] = useState<InputMode>("url");
  const [prUrl, setPrUrl] = useState<string>("");
  const [rawDiff, setRawDiff] = useState<string>("");

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isStreaming) {
      return;
    }
    if (mode === "url") {
      const trimmed = prUrl.trim();
      if (!trimmed) {
        return;
      }
      onStartReview({ pr_url: trimmed }, null);
    } else {
      const trimmed = rawDiff.trim();
      if (!trimmed) {
        return;
      }
      onStartReview({ raw_diff: trimmed, pr_title: "Custom Unified Diff" }, null);
    }
  };

  const canSubmit =
    mode === "url" ? prUrl.trim().length > 0 : rawDiff.trim().length > 0;

  return (
    <section className="rounded-md border border-[#30363D] bg-[#161B22]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#30363D] px-4 py-2.5">
        <div className="flex items-center gap-1 rounded-md border border-[#30363D] bg-[#0D1117] p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode("url")}
            className={`flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors ${
              mode === "url"
                ? "bg-[#21262D] text-[#E6EDF3]"
                : "text-[#8B949E] hover:text-[#E6EDF3]"
            }`}
          >
            <Link2 className="h-3.5 w-3.5" />
            GitHub PR URL
          </button>
          <button
            type="button"
            onClick={() => setMode("diff")}
            className={`flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors ${
              mode === "diff"
                ? "bg-[#21262D] text-[#E6EDF3]"
                : "text-[#8B949E] hover:text-[#E6EDF3]"
            }`}
          >
            <Code2 className="h-3.5 w-3.5" />
            Raw Unified Diff
          </button>
        </div>

        <span className="font-mono text-[11px] text-[#8B949E]">
          POST /review/stream · SSE
        </span>
      </div>

      <form onSubmit={handleSubmit} className="p-4">
        {mode === "url" ? (
          <div className="flex flex-col gap-2.5 sm:flex-row">
            <input
              type="url"
              value={prUrl}
              onChange={(e) => setPrUrl(e.target.value)}
              placeholder="https://github.com/owner/repo/pull/123"
              disabled={isStreaming}
              className="flex-1 rounded-md border border-[#30363D] bg-[#0D1117] px-3 py-2 font-mono text-xs text-[#E6EDF3] placeholder-[#6E7681] focus:border-[#8B949E] focus:outline-none disabled:opacity-60"
            />
            {isStreaming ? (
              <button
                type="button"
                onClick={onCancelReview}
                className="inline-flex items-center justify-center gap-1.5 rounded-md border border-[#DA3633] bg-[#DA3633]/15 px-4 py-2 text-xs font-medium text-[#F85149] hover:bg-[#DA3633]/25"
              >
                <Square className="h-3.5 w-3.5" />
                Cancel Run
              </button>
            ) : (
              <button
                type="submit"
                disabled={!canSubmit}
                className="inline-flex items-center justify-center gap-1.5 rounded-md border border-[#2EA043]/60 bg-[#238636] px-4 py-2 text-xs font-medium text-white hover:bg-[#2EA043] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Play className="h-3.5 w-3.5" />
                Run Review
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-2.5">
            <textarea
              rows={5}
              value={rawDiff}
              onChange={(e) => setRawDiff(e.target.value)}
              placeholder="Paste unified git diff (diff --git a/... b/...)"
              disabled={isStreaming}
              className="w-full rounded-md border border-[#30363D] bg-[#0D1117] p-3 font-mono text-xs text-[#E6EDF3] placeholder-[#6E7681] focus:border-[#8B949E] focus:outline-none disabled:opacity-60"
            />
            <div className="flex justify-end">
              {isStreaming ? (
                <button
                  type="button"
                  onClick={onCancelReview}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#DA3633] bg-[#DA3633]/15 px-4 py-2 text-xs font-medium text-[#F85149] hover:bg-[#DA3633]/25"
                >
                  <Square className="h-3.5 w-3.5" />
                  Cancel Run
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!canSubmit}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#2EA043]/60 bg-[#238636] px-4 py-2 text-xs font-medium text-white hover:bg-[#2EA043] disabled:cursor-not-allowed disabled:opacity-45"
                >
                  <Play className="h-3.5 w-3.5" />
                  Review Diff
                </button>
              )}
            </div>
          </div>
        )}
      </form>

      <div className="border-t border-[#30363D] bg-[#0D1117]/40 px-4 py-3">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[11px] font-medium uppercase tracking-wider text-[#8B949E]">
            One-Click Sample PRs
          </span>
          <span className="font-mono text-[11px] text-[#6E7681]">
            {samples.length} bundled benchmarks
          </span>
        </div>

        <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
          {samples.map((sample) => {
            const isActive = activeSampleId === sample.id;
            return (
              <button
                key={sample.id}
                type="button"
                disabled={isStreaming}
                onClick={() => onStartReview({ sample_id: sample.id }, sample.id)}
                className={`group flex flex-col items-start rounded-md border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${
                  isActive
                    ? "border-[#8B949E] bg-[#21262D]"
                    : "border-[#30363D] bg-[#161B22] hover:border-[#484F58] hover:bg-[#1C2128]"
                }`}
              >
                <div className="flex w-full items-center justify-between gap-2">
                  <span className="truncate text-xs font-semibold text-[#E6EDF3]">
                    {sample.title}
                  </span>
                  <span className="shrink-0 font-mono text-[11px] text-[#8B949E]">
                    #{sample.pr_number}
                  </span>
                </div>

                <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-[#8B949E]">
                  {sample.subtitle}
                </p>

                <div className="mt-2.5 flex w-full items-center justify-between gap-2 pt-1">
                  <span className="inline-flex items-center gap-1 truncate font-mono text-[11px] text-[#C9D1D9]">
                    <FileCode2 className="h-3 w-3 shrink-0 text-[#8B949E]" />
                    {sample.diff_preview_files[0]}
                  </span>
                  <span className="shrink-0 font-mono text-[10px] text-[#8B949E] group-hover:text-[#E6EDF3]">
                    Run →
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}

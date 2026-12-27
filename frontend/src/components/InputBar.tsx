import { type FormEvent, useEffect, useState } from "react";
import {
  Code2,
  FileCode2,
  GitPullRequest,
  Link2,
  Loader2,
  Play,
  RefreshCw,
  Square,
} from "lucide-react";
import { fetchRealPRs } from "../api/reviewClient";
import type {
  RealPRItem,
  ReviewMode,
  ReviewRequestPayload,
  SamplePR,
} from "../types/review";

interface InputBarProps {
  samples: SamplePR[];
  curatedRepos: string[];
  activeSampleId: string | null;
  reviewMode: ReviewMode;
  isStreaming: boolean;
  onChangeReviewMode: (mode: ReviewMode) => void;
  onStartReview: (payload: ReviewRequestPayload, sampleId: string | null) => void;
  onCancelReview: () => void;
}

type InputMode = "url" | "real_prs" | "diff";

export function InputBar({
  samples,
  curatedRepos,
  activeSampleId,
  reviewMode,
  isStreaming,
  onChangeReviewMode,
  onStartReview,
  onCancelReview,
}: InputBarProps) {
  const [mode, setMode] = useState<InputMode>("url");
  const [prUrl, setPrUrl] = useState<string>("");
  const [rawDiff, setRawDiff] = useState<string>("");

  // Real GitHub PR browser state
  const [selectedRepo, setSelectedRepo] = useState<string>(
    curatedRepos[0] || "fastapi/fastapi"
  );
  const [repoInput, setRepoInput] = useState<string>(
    curatedRepos[0] || "fastapi/fastapi"
  );
  const [realPrs, setRealPrs] = useState<RealPRItem[]>([]);
  const [loadingPrs, setLoadingPrs] = useState<boolean>(false);
  const [realPrError, setRealPrError] = useState<string | null>(null);

  const loadRepoPrs = async (repo: string) => {
    const cleaned = repo.trim();
    if (!cleaned) return;
    setLoadingPrs(true);
    setRealPrError(null);
    setSelectedRepo(cleaned);
    try {
      const items = await fetchRealPRs(cleaned, 6);
      setRealPrs(items);
    } catch (err: unknown) {
      setRealPrError(err instanceof Error ? err.message : "Failed to fetch PRs");
      setRealPrs([]);
    } finally {
      setLoadingPrs(false);
    }
  };

  useEffect(() => {
    if (mode === "real_prs" && realPrs.length === 0 && !loadingPrs && !realPrError) {
      void loadRepoPrs(selectedRepo);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isStreaming) return;
    if (mode === "url") {
      const trimmed = prUrl.trim();
      if (!trimmed) return;
      onStartReview({ pr_url: trimmed, review_mode: reviewMode }, null);
    } else if (mode === "diff") {
      const trimmed = rawDiff.trim();
      if (!trimmed) return;
      onStartReview(
        { raw_diff: trimmed, pr_title: "Custom Unified Diff", review_mode: reviewMode },
        null
      );
    } else if (mode === "real_prs") {
      void loadRepoPrs(repoInput);
    }
  };

  const canSubmit =
    mode === "url" ? prUrl.trim().length > 0 : rawDiff.trim().length > 0;

  return (
    <section className="rounded-md border border-[#30363D] bg-[#161B22]">
      {/* Mode bar + Cross-Model toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#30363D] px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1 rounded-md border border-[#30363D] bg-[#0D1117] p-0.5 text-xs">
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
            onClick={() => setMode("real_prs")}
            className={`flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors ${
              mode === "real_prs"
                ? "bg-[#21262D] text-[#E6EDF3]"
                : "text-[#8B949E] hover:text-[#E6EDF3]"
            }`}
          >
            <GitPullRequest className="h-3.5 w-3.5" />
            Real OSS PRs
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

        {/* Cross-Model vs Same-Model routing selector */}
        <div className="flex items-center gap-2">
          <span className="hidden font-mono text-[11px] text-[#8B949E] sm:inline">
            Routing:
          </span>
          <div className="flex items-center gap-0.5 rounded-md border border-[#30363D] bg-[#0D1117] p-0.5 font-mono text-[11px]">
            <button
              type="button"
              disabled={isStreaming}
              onClick={() => onChangeReviewMode("cross_model")}
              className={`rounded px-2 py-0.5 transition-colors ${
                reviewMode === "cross_model"
                  ? "bg-[#21262D] text-[#E6EDF3]"
                  : "text-[#8B949E] hover:text-[#E6EDF3]"
              }`}
              title="Groq parallel specialists audited by a Gemini Adversarial Critic (eliminates same-model confirmation bias)"
            >
              Cross-Model
            </button>
            <button
              type="button"
              disabled={isStreaming}
              onClick={() => onChangeReviewMode("same_model")}
              className={`rounded px-2 py-0.5 transition-colors ${
                reviewMode === "same_model"
                  ? "bg-[#21262D] text-[#E6EDF3]"
                  : "text-[#8B949E] hover:text-[#E6EDF3]"
              }`}
              title="Run specialists and Critic on the same configured primary provider"
            >
              Same-Model
            </button>
          </div>
        </div>
      </div>

      {/* Active Input Body */}
      <form onSubmit={handleSubmit} className="p-4">
        {mode === "url" && (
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
        )}

        {mode === "real_prs" && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              {(curatedRepos.length > 0
                ? curatedRepos
                : ["fastapi/fastapi", "expressjs/express", "encode/httpx", "pallets/flask"]
              ).map((repo) => (
                <button
                  key={repo}
                  type="button"
                  onClick={() => {
                    setRepoInput(repo);
                    void loadRepoPrs(repo);
                  }}
                  className={`rounded-md border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                    selectedRepo === repo
                      ? "border-[#8B949E] bg-[#21262D] text-[#E6EDF3]"
                      : "border-[#30363D] bg-[#0D1117] text-[#8B949E] hover:text-[#E6EDF3]"
                  }`}
                >
                  {repo}
                </button>
              ))}

              <div className="flex flex-1 items-center gap-1.5">
                <input
                  type="text"
                  value={repoInput}
                  onChange={(e) => setRepoInput(e.target.value)}
                  placeholder="owner/repo"
                  className="min-w-[160px] flex-1 rounded-md border border-[#30363D] bg-[#0D1117] px-2.5 py-1 font-mono text-xs text-[#E6EDF3] placeholder-[#6E7681] focus:border-[#8B949E] focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={loadingPrs}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#21262D] px-3 py-1 text-xs font-medium text-[#E6EDF3] hover:border-[#484F58]"
                >
                  {loadingPrs ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-[#E3B341]" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5 text-[#8B949E]" />
                  )}
                  Load PRs
                </button>
              </div>
            </div>

            {realPrError && (
              <div className="rounded border border-[#DA3633]/50 bg-[#DA3633]/10 px-3 py-2 text-xs text-[#F85149]">
                {realPrError}
              </div>
            )}

            {loadingPrs ? (
              <div className="flex items-center justify-center gap-2 py-4 font-mono text-xs text-[#8B949E]">
                <Loader2 className="h-4 w-4 animate-spin text-[#E3B341]" />
                Fetching live open PRs from {selectedRepo}...
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                {realPrs.map((pr) => (
                  <button
                    key={pr.url}
                    type="button"
                    disabled={isStreaming}
                    onClick={() => {
                      setPrUrl(pr.url);
                      onStartReview(
                        { pr_url: pr.url, pr_title: pr.title, review_mode: reviewMode },
                        null
                      );
                    }}
                    className="group flex flex-col items-start rounded-md border border-[#30363D] bg-[#0D1117] p-2.5 text-left transition-colors hover:border-[#484F58] hover:bg-[#1C2128] disabled:opacity-50"
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="truncate text-xs font-medium text-[#E6EDF3]">
                        {pr.title}
                      </span>
                      <span className="shrink-0 font-mono text-[11px] text-[#8B949E]">
                        #{pr.number}
                      </span>
                    </div>
                    <div className="mt-1.5 flex w-full items-center justify-between gap-2 font-mono text-[10.5px] text-[#8B949E]">
                      <span className="truncate">
                        {pr.author} · {pr.branch} → {pr.base_branch}
                      </span>
                      <span className="shrink-0 text-[#3FB950] opacity-80 group-hover:opacity-100">
                        Audit →
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {mode === "diff" && (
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

      {/* One-Click Sample PRs Strip */}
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
                onClick={() =>
                  onStartReview(
                    { sample_id: sample.id, review_mode: reviewMode },
                    sample.id
                  )
                }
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

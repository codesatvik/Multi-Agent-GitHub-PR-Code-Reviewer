import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Ban, CheckCircle2, GitPullRequest } from "lucide-react";
import {
  fetchHealth,
  fetchReviewById,
  fetchReviews,
  fetchSamples,
  streamReview,
} from "./api/reviewClient";
import { CriticRejectionsTab } from "./components/CriticRejectionsTab";
import { Header } from "./components/Header";
import { HistoryDrawer } from "./components/HistoryDrawer";
import { InputBar } from "./components/InputBar";
import { PipelineChecksBar } from "./components/PipelineChecksBar";
import { PRHeaderChrome } from "./components/PRHeaderChrome";
import { PublishGitHubModal } from "./components/PublishGitHubModal";
import { VerifiedReviewTab } from "./components/VerifiedReviewTab";
import type {
  CheckNodeId,
  CheckNodeState,
  DiffParsedEvent,
  FunnelStats,
  HealthStatus,
  ReviewMode,
  ReviewReport,
  ReviewRequestPayload,
  ReviewSummaryItem,
  SamplePR,
} from "./types/review";

type ActiveTab = "verified" | "rejected";

function createInitialChecks(): CheckNodeState[] {
  return [
    {
      id: "parse_diff",
      checkName: "diff-parser",
      description: "Risk-rank files, filter lockfiles/binaries, map line numbers",
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "context_enrichment",
      checkName: "context-enrichment",
      description: "Fetch GitHub full-file context & index MongoDB AI memory",
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "static_analyzer",
      checkName: "static-ast",
      description: "Deterministic Python AST & JS/TS security/async rules (0 tok)",
      parallel: true,
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "security_agent",
      checkName: "security-bot",
      description: "Audit injection, hardcoded secrets, auth bypass, SSRF",
      parallel: true,
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "logic_bug_agent",
      checkName: "logic-bot",
      description: "Audit race conditions, null dereferences, edge cases",
      parallel: true,
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "performance_agent",
      checkName: "perf-bot",
      description: "Audit N+1 queries, blocking sync I/O, memory leaks",
      parallel: true,
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "deduplicate_findings",
      checkName: "deduplicator",
      description: "Merge AST + LLM parallel findings and remove overlaps",
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "adversarial_critic",
      checkName: "adversarial-critic",
      description: "Cross-model gate: full-file mitigation + MongoDB RAG + >=70% bar",
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
    {
      id: "synthesize_report",
      checkName: "report-synthesizer",
      description: "Compute Risk Score, token cost & persist to MongoDB Atlas",
      status: "idle",
      latencyMs: null,
      detail: null,
      modelUsed: null,
      error: null,
    },
  ];
}

function checksFromSavedReport(saved: ReviewReport): CheckNodeState[] {
  return createInitialChecks().map((check) => {
    const latency = saved.node_latencies_ms[check.id] ?? null;
    const model = saved.models_used[check.id] ?? null;
    return {
      ...check,
      status: latency !== null ? "completed" : "idle",
      latencyMs: latency,
      modelUsed: model,
      detail:
        check.id === "synthesize_report"
          ? `${saved.merge_recommendation} (Risk ${saved.risk_score}/100 · ${saved.persisted_to})`
          : check.id === "adversarial_critic"
            ? `${saved.funnel.verified_count} verified · ${saved.funnel.rejected_count} dismissed`
            : check.description,
    };
  });
}

const EMPTY_FUNNEL: FunnelStats = {
  raw_findings_count: 0,
  static_findings_count: 0,
  deduplicated_count: 0,
  rejected_count: 0,
  verified_count: 0,
};

export function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [samples, setSamples] = useState<SamplePR[]>([]);
  const [activeSampleId, setActiveSampleId] = useState<string | null>(null);
  const [reviewMode, setReviewMode] = useState<ReviewMode>("cross_model");

  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [checks, setChecks] = useState<CheckNodeState[]>(createInitialChecks);
  const [funnel, setFunnel] = useState<FunnelStats>(EMPTY_FUNNEL);
  const [parsedDiff, setParsedDiff] = useState<DiffParsedEvent | null>(null);
  const [report, setReport] = useState<ReviewReport | null>(null);
  const [totalLatencyMs, setTotalLatencyMs] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<ActiveTab>("verified");

  // History drawer & Publish modal
  const [historyOpen, setHistoryOpen] = useState<boolean>(false);
  const [historyItems, setHistoryItems] = useState<ReviewSummaryItem[]>([]);
  const [loadingHistory, setLoadingHistory] = useState<boolean>(false);
  const [publishOpen, setPublishOpen] = useState<boolean>(false);

  const abortRef = useRef<AbortController | null>(null);

  const refreshHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const list = await fetchReviews(25);
      setHistoryItems(list);
    } catch {
      // ignore if offline
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((h) => {
        if (active) {
          setHealth(h);
          setReviewMode(h.review_mode);
          setHealthError(null);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setHealthError(err instanceof Error ? err.message : "Backend unavailable");
        }
      });

    fetchSamples()
      .then((list) => {
        if (active) setSamples(list);
      })
      .catch(() => {
        // handled by health banner
      });

    void refreshHistory();

    return () => {
      active = false;
    };
  }, [refreshHistory]);

  const updateCheck = useCallback(
    (nodeId: CheckNodeId, updater: (prev: CheckNodeState) => CheckNodeState) => {
      setChecks((current) =>
        current.map((item) => (item.id === nodeId ? updater(item) : item))
      );
    },
    []
  );

  const handleCancelReview = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
  }, []);

  const handleSelectSavedReview = useCallback(async (reviewId: string) => {
    setHistoryOpen(false);
    setStreamError(null);
    try {
      const saved = await fetchReviewById(reviewId);
      setReport(saved);
      setParsedDiff(null);
      setFunnel(saved.funnel);
      setChecks(checksFromSavedReport(saved));
      setTotalLatencyMs(saved.total_latency_ms);
      setActiveSampleId(null);
      setActiveTab("verified");
    } catch (err: unknown) {
      setStreamError(
        err instanceof Error ? err.message : "Failed to load saved review"
      );
    }
  }, []);

  const handleStartReview = useCallback(
    async (payload: ReviewRequestPayload, sampleId: string | null) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setActiveSampleId(sampleId);
      setIsStreaming(true);
      setStreamError(null);
      setChecks(createInitialChecks());
      setFunnel(EMPTY_FUNNEL);
      setParsedDiff(null);
      setReport(null);
      setTotalLatencyMs(null);
      setActiveTab("verified");

      try {
        await streamReview(
          { ...payload, review_mode: payload.review_mode ?? reviewMode },
          {
            onNodeStarted: (evt) => {
              updateCheck(evt.node, (prev) => ({
                ...prev,
                status: "running",
                error: null,
              }));
            },
            onDiffParsed: (evt) => {
              setParsedDiff(evt);
            },
            onNodeCompleted: (evt) => {
              let detail: string | null = null;
              if (evt.node === "parse_diff" && evt.files_count !== undefined) {
                detail = `${evt.files_count} file(s) parsed${evt.skipped_count ? ` · ${evt.skipped_count} skipped` : ""}`;
              } else if (evt.node === "context_enrichment") {
                const ctxCount = evt.full_context_files?.length ?? 0;
                const memCount = evt.memory_patterns_indexed ?? 0;
                detail = `${ctxCount} full-file context · ${memCount} memory patterns indexed`;
              } else if (
                evt.node === "static_analyzer" ||
                evt.node === "security_agent" ||
                evt.node === "logic_bug_agent" ||
                evt.node === "performance_agent"
              ) {
                const count = evt.findings_count ?? 0;
                detail = `${count} candidate ${count === 1 ? "finding" : "findings"}`;
                if (count > 0) {
                  setFunnel((prev) => ({
                    ...prev,
                    raw_findings_count: prev.raw_findings_count + count,
                    static_findings_count:
                      evt.node === "static_analyzer"
                        ? prev.static_findings_count + count
                        : prev.static_findings_count,
                  }));
                }
              } else if (evt.node === "deduplicate_findings") {
                detail = `${evt.raw_findings_count ?? 0} raw → ${evt.deduplicated_count ?? 0} unique`;
                setFunnel((prev) => ({
                  ...prev,
                  raw_findings_count: evt.raw_findings_count ?? prev.raw_findings_count,
                  deduplicated_count: evt.deduplicated_count ?? prev.deduplicated_count,
                }));
              } else if (evt.node === "adversarial_critic" && evt.funnel) {
                const ragNote =
                  evt.memory_hits_count && evt.memory_hits_count > 0
                    ? ` · ${evt.memory_hits_count} memory hit(s)`
                    : "";
                detail = `${evt.funnel.verified_count} verified · ${evt.funnel.rejected_count} dismissed${ragNote}`;
                setFunnel(evt.funnel);
              } else if (evt.node === "synthesize_report" && evt.merge_recommendation) {
                detail = `${evt.merge_recommendation} (Risk ${evt.risk_score ?? 0}/100${evt.persisted_to && evt.persisted_to !== "none" ? ` · saved:${evt.persisted_to}` : ""})`;
              }

              updateCheck(evt.node, (prev) => ({
                ...prev,
                status: "completed",
                latencyMs: evt.latency_ms,
                detail: detail ?? prev.detail,
                modelUsed: evt.model_used ?? prev.modelUsed,
              }));
            },
            onNodeError: (evt) => {
              if (evt.funnel) {
                setFunnel(evt.funnel);
              }
              updateCheck(evt.node, (prev) => ({
                ...prev,
                status: "error",
                latencyMs: evt.latency_ms,
                error: evt.error,
              }));
            },
            onFinalReport: (finalReport) => {
              setReport(finalReport);
              setFunnel(finalReport.funnel);
              void refreshHistory();
            },
            onStreamError: (evt) => {
              setStreamError(evt.message);
            },
            onDone: (evt) => {
              setTotalLatencyMs(evt.total_latency_ms);
              setIsStreaming(false);
            },
          },
          controller.signal
        );
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setStreamError(
          err instanceof Error ? err.message : "Failed to stream PR review."
        );
        setIsStreaming(false);
      }
    },
    [refreshHistory, reviewMode, updateCheck]
  );

  const hasSession = isStreaming || parsedDiff !== null || report !== null;
  const activeFiles = report?.files ?? parsedDiff?.files ?? [];
  const verifiedFindings = report?.verified_findings ?? [];
  const rejectedFindings = report?.rejected_findings ?? [];
  const isRealGitHubPr = Boolean(
    report?.pr_html_url && report.pr_html_url.startsWith("https://github.com/")
  );

  return (
    <div className="min-h-screen bg-[#0D1117] text-[#E6EDF3]">
      <Header
        health={health}
        healthError={healthError}
        historyCount={historyItems.length}
        onOpenHistory={() => {
          setHistoryOpen(true);
          void refreshHistory();
        }}
      />

      <main className="mx-auto max-w-[1280px] space-y-4 px-4 py-5 sm:px-6">
        <InputBar
          samples={samples}
          curatedRepos={health?.curated_real_repos ?? []}
          activeSampleId={activeSampleId}
          reviewMode={reviewMode}
          isStreaming={isStreaming}
          onChangeReviewMode={setReviewMode}
          onStartReview={handleStartReview}
          onCancelReview={handleCancelReview}
        />

        {streamError && (
          <div className="flex items-start gap-2.5 rounded-md border border-[#DA3633]/60 bg-[#DA3633]/12 px-4 py-3 text-xs text-[#F85149]">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <div className="font-semibold">Review Stream Error</div>
              <p className="mt-0.5 text-[#E6EDF3]">{streamError}</p>
            </div>
          </div>
        )}

        {hasSession ? (
          <>
            {(parsedDiff || report) && (
              <PRHeaderChrome
                title={report?.pr_title ?? parsedDiff?.pr_title ?? "Pull Request Review"}
                prNumber={report?.pr_number ?? parsedDiff?.pr_number ?? null}
                branchName={report?.branch_name ?? parsedDiff?.branch_name ?? "feat/pr-review"}
                baseBranch={report?.base_branch ?? parsedDiff?.base_branch ?? "main"}
                commitSha={report?.commit_sha ?? parsedDiff?.commit_sha ?? "HEAD"}
                fileCount={activeFiles.length}
                additions={report?.total_additions ?? parsedDiff?.total_additions ?? 0}
                deletions={report?.total_deletions ?? parsedDiff?.total_deletions ?? 0}
                riskScore={report?.risk_score ?? null}
                mergeRecommendation={report?.merge_recommendation ?? null}
                reviewMode={report?.review_mode ?? parsedDiff?.review_mode ?? reviewMode}
                skippedCount={report?.skipped_files.length ?? parsedDiff?.skipped_files.length ?? 0}
                truncated={report?.truncated ?? parsedDiff?.truncated ?? false}
                tokenUsage={report?.token_usage ?? null}
                fullContextCount={report?.full_file_context_files.length ?? 0}
                memoryHitsCount={report?.memory_hits_used.length ?? 0}
                persistedTo={report?.persisted_to ?? "none"}
                canPublish={Boolean(report && report.review_id)}
                onOpenPublish={() => setPublishOpen(true)}
              />
            )}

            <PipelineChecksBar
              checks={checks}
              funnel={funnel}
              isStreaming={isStreaming}
              totalLatencyMs={totalLatencyMs ?? report?.total_latency_ms ?? null}
              mergeRecommendation={report?.merge_recommendation ?? null}
            />

            <div className="border-b border-[#30363D]">
              <nav className="flex gap-1" aria-label="Review workspace tabs">
                <button
                  type="button"
                  onClick={() => setActiveTab("verified")}
                  className={`inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-xs font-medium transition-colors ${
                    activeTab === "verified"
                      ? "border-[#F78166] text-[#E6EDF3]"
                      : "border-transparent text-[#8B949E] hover:border-[#30363D] hover:text-[#E6EDF3]"
                  }`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5 text-[#3FB950]" />
                  <span>Verified Review</span>
                  <span className="rounded-full bg-[#21262D] px-2 py-0.5 font-mono text-[11px] text-[#C9D1D9]">
                    {verifiedFindings.length}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setActiveTab("rejected")}
                  className={`inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-xs font-medium transition-colors ${
                    activeTab === "rejected"
                      ? "border-[#F78166] text-[#E6EDF3]"
                      : "border-transparent text-[#8B949E] hover:border-[#30363D] hover:text-[#E6EDF3]"
                  }`}
                >
                  <Ban className="h-3.5 w-3.5 text-[#E3B341]" />
                  <span>Critic Rejections</span>
                  <span className="rounded-full bg-[#21262D] px-2 py-0.5 font-mono text-[11px] text-[#C9D1D9]">
                    {rejectedFindings.length}
                  </span>
                </button>
              </nav>
            </div>

            {activeTab === "verified" ? (
              <VerifiedReviewTab
                reviewId={report?.review_id ?? null}
                files={activeFiles}
                verifiedFindings={verifiedFindings}
                rejectedCount={rejectedFindings.length}
                summary={report?.summary ?? null}
                isStreaming={isStreaming}
              />
            ) : (
              <CriticRejectionsTab
                rejectedFindings={rejectedFindings}
                isStreaming={isStreaming}
              />
            )}
          </>
        ) : (
          <section className="rounded-md border border-[#30363D] bg-[#161B22] px-6 py-12 text-center">
            <GitPullRequest className="mx-auto h-7 w-7 text-[#8B949E]" />
            <h2 className="mt-3 text-sm font-semibold text-[#E6EDF3]">
              Ready to audit a pull request
            </h2>
            <p className="mx-auto mt-1.5 max-w-xl text-xs leading-relaxed text-[#8B949E]">
              Paste a public GitHub PR URL, browse live open-source PRs, or run one of
              the 3 bundled sample PRs above. SentinelPR v2 combines deterministic AST
              analysis, cross-model parallel specialists, GitHub full-file context, and
              a MongoDB AI memory-backed Adversarial Critic.
            </p>
          </section>
        )}
      </main>

      <HistoryDrawer
        open={historyOpen}
        items={historyItems}
        loading={loadingHistory}
        activeReviewId={report?.review_id ?? null}
        onClose={() => setHistoryOpen(false)}
        onSelectReview={(id) => void handleSelectSavedReview(id)}
      />

      <PublishGitHubModal
        open={publishOpen}
        reviewId={report?.review_id ?? null}
        isRealGitHubPr={isRealGitHubPr}
        onClose={() => setPublishOpen(false)}
      />
    </div>
  );
}

export default App;

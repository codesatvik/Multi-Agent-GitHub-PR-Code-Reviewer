import { useEffect, useState } from "react";
import { Check, CheckCircle2, Copy, ExternalLink, Loader2, Send, X } from "lucide-react";
import { publishReviewToGitHub } from "../api/reviewClient";
import type { PublishGitHubResponse } from "../types/review";

interface PublishGitHubModalProps {
  open: boolean;
  reviewId: string | null;
  isRealGitHubPr: boolean;
  onClose: () => void;
}

export function PublishGitHubModal({
  open,
  reviewId,
  isRealGitHubPr,
  onClose,
}: PublishGitHubModalProps) {
  const [loading, setLoading] = useState<boolean>(false);
  const [posting, setPosting] = useState<boolean>(false);
  const [preview, setPreview] = useState<PublishGitHubResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<boolean>(false);

  useEffect(() => {
    if (!open || !reviewId) return;
    let active = true;
    setLoading(true);
    setError(null);
    setPreview(null);

    publishReviewToGitHub(reviewId, { dry_run: true })
      .then((res) => {
        if (active) setPreview(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to generate preview");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [open, reviewId]);

  if (!open || !reviewId) return null;

  const handleCopyJson = async () => {
    if (!preview) return;
    try {
      await navigator.clipboard.writeText(
        JSON.stringify(preview.payload_preview, null, 2)
      );
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore
    }
  };

  const handleConfirmPost = async () => {
    if (!reviewId || posting) return;
    setPosting(true);
    setError(null);
    try {
      const res = await publishReviewToGitHub(reviewId, { dry_run: false });
      setPreview(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "GitHub publish failed");
    } finally {
      setPosting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-md border border-[#30363D] bg-[#161B22]">
        <div className="flex items-center justify-between border-b border-[#30363D] px-4 py-3">
          <div className="flex items-center gap-2">
            <Send className="h-4 w-4 text-[#3FB950]" />
            <h2 className="text-sm font-semibold text-[#E6EDF3]">
              GitHub Pull Request Review Payload
            </h2>
            <span className="rounded border border-[#30363D] bg-[#0D1117] px-2 py-0.5 font-mono text-[10.5px] text-[#8B949E]">
              {preview?.posted ? "POSTED" : "DRY-RUN PREVIEW"}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-[#8B949E] hover:bg-[#21262D] hover:text-[#E6EDF3]"
            aria-label="Close publish modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4 text-xs">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-10 font-mono text-[#8B949E]">
              <Loader2 className="h-4 w-4 animate-spin text-[#E3B341]" />
              Formatting GitHub PR review comments...
            </div>
          ) : error ? (
            <div className="rounded border border-[#DA3633]/60 bg-[#DA3633]/12 p-3 text-[#F85149]">
              {error}
            </div>
          ) : preview ? (
            <>
              {preview.posted && (
                <div className="flex items-center justify-between rounded border border-[#2EA043]/60 bg-[#238636]/15 px-3 py-2 text-[#3FB950]">
                  <span className="inline-flex items-center gap-1.5 font-medium">
                    <CheckCircle2 className="h-4 w-4" />
                    Published review ({preview.comments_count} inline comment(s)) to GitHub
                  </span>
                  {preview.review_url && (
                    <a
                      href={preview.review_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-mono underline"
                    >
                      Open PR <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#30363D] bg-[#0D1117] px-3 py-2 font-mono text-[11px] text-[#C9D1D9]">
                <span>Target: {preview.pr_url}</span>
                <span>
                  Event: <strong className="text-[#E6EDF3]">{preview.event}</strong> ·{" "}
                  {preview.comments_count} inline thread(s)
                </span>
              </div>

              <pre className="max-h-96 overflow-auto rounded-md border border-[#30363D] bg-[#0D1117] p-3 font-mono text-[11.5px] leading-relaxed text-[#C9D1D9]">
                {JSON.stringify(preview.payload_preview, null, 2)}
              </pre>
            </>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#30363D] bg-[#0D1117]/60 px-4 py-3">
          <button
            type="button"
            onClick={handleCopyJson}
            disabled={!preview}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#21262D] px-3 py-1.5 font-mono text-xs text-[#E6EDF3] hover:border-[#484F58] disabled:opacity-50"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-[#3FB950]" />
                Copied JSON
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5 text-[#8B949E]" />
                Copy GitHub Payload
              </>
            )}
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-[#30363D] bg-[#161B22] px-3 py-1.5 text-xs text-[#C9D1D9] hover:text-[#E6EDF3]"
            >
              Close
            </button>
            {isRealGitHubPr && !preview?.posted && (
              <button
                type="button"
                disabled={posting || !preview}
                onClick={() => void handleConfirmPost()}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#2EA043]/60 bg-[#238636] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#2EA043] disabled:opacity-50"
              >
                {posting ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Send className="h-3.5 w-3.5" />
                )}
                Confirm & Post to GitHub
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

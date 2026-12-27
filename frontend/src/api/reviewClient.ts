import type {
  DiffParsedEvent,
  FeedbackRequestPayload,
  FeedbackResponse,
  HealthStatus,
  NodeCompletedEvent,
  NodeErrorEvent,
  NodeStartedEvent,
  PublishGitHubRequestPayload,
  PublishGitHubResponse,
  RealPRItem,
  ReviewReport,
  ReviewRequestPayload,
  ReviewSummaryItem,
  SamplePR,
  StreamDoneEvent,
  StreamErrorEvent,
} from "../types/review";

export const API_BASE_URL: string =
  (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/+$/, "") ||
  "http://127.0.0.1:8000";

export interface ReviewStreamCallbacks {
  onNodeStarted: (data: NodeStartedEvent) => void;
  onNodeCompleted: (data: NodeCompletedEvent) => void;
  onNodeError: (data: NodeErrorEvent) => void;
  onDiffParsed: (data: DiffParsedEvent) => void;
  onFinalReport: (data: ReviewReport) => void;
  onStreamError: (data: StreamErrorEvent) => void;
  onDone: (data: StreamDoneEvent) => void;
}

async function parseErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string };
    if (body.detail) {
      return body.detail;
    }
  } catch {
    // non-JSON error
  }
  return fallback;
}

export async function fetchHealth(): Promise<HealthStatus> {
  const response = await fetch(`${API_BASE_URL}/health`);
  if (!response.ok) {
    throw new Error(`Health check failed (${response.status})`);
  }
  return (await response.json()) as HealthStatus;
}

export async function fetchSamples(): Promise<SamplePR[]> {
  const response = await fetch(`${API_BASE_URL}/samples`);
  if (!response.ok) {
    throw new Error(`Failed to fetch sample PRs (${response.status})`);
  }
  return (await response.json()) as SamplePR[];
}

export async function fetchRealPRs(repo: string, limit = 6): Promise<RealPRItem[]> {
  const params = new URLSearchParams({ repo, limit: String(limit) });
  const response = await fetch(`${API_BASE_URL}/real-prs?${params.toString()}`);
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, `Failed to load PRs for ${repo}`));
  }
  return (await response.json()) as RealPRItem[];
}

export async function fetchReviews(limit = 20): Promise<ReviewSummaryItem[]> {
  const response = await fetch(`${API_BASE_URL}/reviews?limit=${limit}`);
  if (!response.ok) {
    throw new Error(`Failed to load review history (${response.status})`);
  }
  return (await response.json()) as ReviewSummaryItem[];
}

export async function fetchReviewById(reviewId: string): Promise<ReviewReport> {
  const response = await fetch(`${API_BASE_URL}/reviews/${encodeURIComponent(reviewId)}`);
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, `Review ${reviewId} not found`));
  }
  return (await response.json()) as ReviewReport;
}

export async function submitFeedback(
  reviewId: string,
  payload: FeedbackRequestPayload
): Promise<FeedbackResponse> {
  const response = await fetch(
    `${API_BASE_URL}/reviews/${encodeURIComponent(reviewId)}/feedback`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Failed to submit feedback"));
  }
  return (await response.json()) as FeedbackResponse;
}

export async function publishReviewToGitHub(
  reviewId: string,
  payload: PublishGitHubRequestPayload
): Promise<PublishGitHubResponse> {
  const response = await fetch(
    `${API_BASE_URL}/reviews/${encodeURIComponent(reviewId)}/publish-github`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Failed to prepare GitHub review"));
  }
  return (await response.json()) as PublishGitHubResponse;
}

function dispatchSseFrame(frame: string, callbacks: ReviewStreamCallbacks): void {
  const lines = frame.split("\n");
  let eventName = "message";
  const dataLines: string[] = [];

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    if (line.startsWith("event:")) {
      eventName = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trimStart());
    }
  }

  if (dataLines.length === 0) {
    return;
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(dataLines.join("\n"));
  } catch {
    return;
  }

  switch (eventName) {
    case "node_started":
      callbacks.onNodeStarted(parsed as NodeStartedEvent);
      break;
    case "node_completed":
      callbacks.onNodeCompleted(parsed as NodeCompletedEvent);
      break;
    case "node_error":
      callbacks.onNodeError(parsed as NodeErrorEvent);
      break;
    case "diff_parsed":
      callbacks.onDiffParsed(parsed as DiffParsedEvent);
      break;
    case "final_report":
      callbacks.onFinalReport(parsed as ReviewReport);
      break;
    case "stream_error":
      callbacks.onStreamError(parsed as StreamErrorEvent);
      break;
    case "done":
      callbacks.onDone(parsed as StreamDoneEvent);
      break;
    default:
      break;
  }
}

export async function streamReview(
  payload: ReviewRequestPayload,
  callbacks: ReviewStreamCallbacks,
  signal: AbortSignal
): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/review/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Review request failed (HTTP ${response.status})`)
    );
  }

  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        if (frame.trim()) {
          dispatchSseFrame(frame, callbacks);
        }
      }
    }
    if (buffer.trim()) {
      dispatchSseFrame(buffer, callbacks);
    }
  } finally {
    reader.releaseLock();
  }
}

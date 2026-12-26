# SentinelPR — Multi-Agent GitHub PR Code Reviewer with Adversarial Critic

A production-grade, locally runnable multi-agent Pull Request code reviewer built with **LangGraph**, **FastAPI SSE**, **Pydantic v2**, and a **GitHub/Linear-grade React + TypeScript workbench**.

Instead of dumping noisy single-prompt LLM comments onto a PR, SentinelPR fans out across **three parallel specialist agents** (Security, Logic Bugs, Performance), deduplicates overlapping findings, and passes every candidate through a skeptical **Adversarial Critic** that attempts to disprove false positives before they ever reach a developer.

---

## Architecture

```mermaid
flowchart LR
    Input["GitHub PR URL (.diff)\nor Raw Unified Diff"] --> Parse["parse_diff\nFilter lockfiles/binaries\nMap exact new-file lines"]

    Parse --> Sec["security_agent\n(Injection, Secrets, SSRF)"]
    Parse --> Logic["logic_bug_agent\n(Races, Nulls, Edge Cases)"]
    Parse --> Perf["performance_agent\n(N+1, Sync I/O in Async)"]

    Sec --> Dedup["deduplicate_findings\n(Annotated operator.add fan-in)"]
    Logic --> Dedup
    Perf --> Dedup

    Dedup --> Critic["adversarial_critic\nDisprove false positives\nDiff-line guard + >=70% gate"]
    Critic --> Synth["synthesize_report\nRisk Score (0-100) &\nMerge Recommendation"]

    Synth --> SSE["FastAPI SSE\nPOST /review/stream"]
    SSE --> UI["React + TypeScript Workbench\nCI Checks · Inline Diff Threads · Dismissed Critic Tab"]
```

### Core Engineering Highlights
- **Parallel LangGraph Fan-Out / Fan-In:** Typed `ReviewState` uses `Annotated[list[Finding], operator.add]` reducers so `security_agent`, `logic_bug_agent`, and `performance_agent` run concurrently and merge deterministically.
- **Adversarial Critic Verification Gate:** Combines deterministic diff-line verification with an adversarial LLM audit that inspects surrounding hunk context for existing mitigations (parameterized SQL, constant-time compare, bounds guards) and rejects findings below the `70%` confidence threshold—preserving every rejected item transparently as a collapsed **Dismissed review thread**.
- **Strict Pydantic v2 Structured Outputs & Fault Tolerance:** Every LLM node enforces strict Pydantic v2 JSON schemas (`gemini-helium` primary, `gemini-3.8-flash` & Groq `llama-3.3-70b-versatile` fallbacks). Single-agent errors emit structured `node_error` SSE events and degrade cleanly without crashing the stream.
- **Domain-Authentic Code-Review Workbench:** GitHub/Linear dark workbench featuring PR Header Chrome, a GitHub Actions-style CI Checks bar for live SSE progress + funnel counts, a dual-gutter Unified Diff Viewer with inline anchored review threads, expandable GitHub-style "Suggested change" patches with 1-click Copy Patch, and collapsed Dismissed Review Threads for Critic rejections.

---

## Tech Stack
- **Backend (`/backend`):** Python 3.11+ (tested on 3.14), FastAPI, Uvicorn, Pydantic v2, LangGraph (`StateGraph`), `langchain-google-genai`, `langchain-groq`, `httpx`, Server-Sent Events (`StreamingResponse`).
- **Frontend (`/frontend`):** React 19, Vite, TypeScript (`strict: true`), Tailwind CSS v4, Lucide React.
- **Evaluation (`/eval`):** Ground-truth 5-PR benchmark harness comparing Precision, Recall, F1, False-Positive Reduction %, and p50/p95 Latency with and without the Adversarial Critic.

---

## Local Setup & Running

### 1. Environment Variables (System Env First)
SentinelPR reads directly from your host OS environment variables first (`GEMINI_API_KEY`, optional `GROQ_API_KEY`, optional `GITHUB_TOKEN`), with `.env` supported only as an optional local fallback (`load_dotenv(override=False)`).

Set `GEMINI_API_KEY` in your shell or OS environment (recommended), or copy `backend/.env.example` to `backend/.env`:

```powershell
# PowerShell
$env:GEMINI_API_KEY = "your-gemini-api-key"
```

```bash
# macOS / Linux
export GEMINI_API_KEY="your-gemini-api-key"
```

Default LLM configuration:
- `LLM_PROVIDER=gemini`
- `GEMINI_MODEL=gemini-helium` (default; deprecated `gemini-2.5-flash` is explicitly rejected)
- `GEMINI_FALLBACK_MODEL=gemini-3.8-flash`
- Optional Groq fallback: `GROQ_API_KEY` + `GROQ_MODEL=llama-3.3-70b-versatile`

### 2. Backend Setup & Run
```powershell
# Windows (PowerShell)
cd backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Frontend Setup & Run
```powershell
# Windows (PowerShell)
cd frontend
npm.cmd install
npm.cmd run dev
```

Open `http://127.0.0.1:5173` in your browser and click any of the **3 built-in Sample PRs** (or paste a public GitHub PR URL).

### 4. Run Tests & Benchmark
```powershell
# Offline backend unit + SSE tests
.\backend\.venv\Scripts\pytest.exe -v backend\tests\test_core.py

# Live 5-PR benchmark (Without Critic vs With Adversarial Critic)
.\backend\.venv\Scripts\python.exe eval\benchmark.py
```

---

## Benchmark Results (Without Critic vs. With Adversarial Critic)

> _Pending live benchmark run (`eval/benchmark.py`) once `GEMINI_API_KEY` is configured._

| Pipeline Mode | TP | FP | FN | Precision | Recall | F1 | p50 Latency | p95 Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Without Critic** | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| **With Adversarial Critic** | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |

**False-Positive Reduction:** _TBD_

---

## Demo Screenshots

> _Pending live end-to-end browser verification screenshots._

1. **Verified Review Workbench (Inline Anchored Diff Threads & CI Checks Bar):** _Placeholder (`docs/screenshots/verified-review.png`)_
2. **Adversarial Critic Dismissed Review Threads:** _Placeholder (`docs/screenshots/critic-rejections.png`)_

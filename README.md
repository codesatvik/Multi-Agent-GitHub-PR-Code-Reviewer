# SentinelPR v2 — Multi-Agent GitHub PR Code Reviewer with Cross-Model Adversarial Critic & MongoDB AI Memory

A production-grade, locally runnable multi-agent Pull Request code reviewer built with **LangGraph**, **FastAPI SSE**, **Pydantic v2**, **Groq + Gemini cross-model routing**, **MongoDB Atlas + Voyage Code Embeddings (`voyage-code-3`)**, and a **GitHub/Linear-grade React + TypeScript workbench**.

Instead of dumping noisy single-prompt LLM comments onto a PR, SentinelPR v2 combines **deterministic AST/rule analysis**, **full-file GitHub context**, **cross-model parallel specialist agents** (Groq specialists audited by a Gemini Adversarial Critic to eliminate same-model confirmation bias), and **MongoDB AI vector memory** that learns from team-dismissed false positives.

---

## v2 Architecture

```mermaid
flowchart LR
    Input["GitHub PR URL\nReal OSS PR Browser\nor Raw Unified Diff"] --> Parse["parse_diff\nRisk-ranked hunks +\ntoken/cost budget"]

    Parse --> Ctx["context_enrichment\nGitHub Full-File API +\nMongoDB AI Vector RAG"]

    Ctx --> AST["static_analyzer\nDeterministic AST/Rules\n(0 LLM tokens)"]
    Ctx --> Sec["security_agent\n(Groq Specialist Tier)"]
    Ctx --> Logic["logic_bug_agent\n(Groq Specialist Tier)"]
    Ctx --> Perf["performance_agent\n(Groq Specialist Tier)"]

    AST --> Dedup["deduplicate_findings\n(Annotated operator.add fan-in)"]
    Sec --> Dedup
    Logic --> Dedup
    Perf --> Dedup

    Dedup --> Critic["adversarial_critic\n(Cross-Model Gemini Tier)\nFull-file mitigation + MongoDB RAG +\nTyped rejection_category + >=70% gate"]
    Critic --> Synth["synthesize_report\nRisk Score · Token/USD Cost ·\nPersist to MongoDB Atlas"]

    Synth --> SSE["FastAPI SSE\nPOST /review/stream"]
    Synth --> GH["Optional GitHub Publish\nPOST /reviews/{id}/publish-github"]
    SSE --> UI["GitHub/Linear Workbench UI\n9 CI Checks · Inline Diff Threads · History · Feedback Loop"]
```

### Key v2 Engineering Capabilities
- **Cross-Model Adversarial Routing (`Groq → Gemini`):** Parallel specialist agents run on Groq (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`) while the skeptical Adversarial Critic runs on Gemini (`gemini-helium` primary, `gemini-3.8-flash` & resilience fallbacks), eliminating same-model confirmation bias with automatic circuit-breaker failover across providers.
- **Deterministic Static-Analysis Pre-Pass (Zero LLM Cost):** Parallel Python AST + JS/TS rule engine (`static_analyzer`) flags hardcoded secrets, blocking `requests.*`/`time.sleep`/`fs.*Sync` inside `async` handlers, guaranteed `seq[len(seq)]` `IndexError`, `eval`/`shell=True`, and unvalidated MongoDB `req.body` queries deterministically before fan-in.
- **GitHub Full-File Context & Risk-Ranked Diff Budgeting:** Uses `GITHUB_TOKEN` to fetch PR metadata (`head.ref`, `head.sha`) and ±35 surrounding lines from full modified files so the Critic verifies upstream sanitizers/middleware outside the diff hunk; under tight token budgets, security-sensitive routes (`auth`, `checkout`, `sql`, `api`) are ranked above tests and docs.
- **MongoDB Atlas Persistence + MongoDB Atlas AI (`voyage-code-3`) Feedback Loop:** Persists every full `ReviewReport` in MongoDB Atlas (`sentinel_pr.reviews`) for Review History replay. Clicking **"Dismiss false positive"** on an inline thread embeds the pattern via MongoDB Atlas AI (`https://ai.mongodb.com/v1/embeddings`, 1024-dim `voyage-code-3`) into `dismissed_patterns` so future reviews retrieve similar team dismissals (`$vectorSearch` with cosine fallback) and reject repeat noise as `LEARNED_DISMISSAL`.
- **Direct GitHub PR Browser & Dry-Run Review Publishing:** Browse live open PRs from public repositories (`fastapi/fastapi`, `expressjs/express`, `encode/httpx`, `pallets/flask`, or any `owner/repo`) and preview or publish native GitHub Pull Request Reviews with ```` ```suggestion ```` blocks (`dry_run=true` preview by default).
- **Domain-Authentic GitHub / Linear Dark Workbench:** Strict `#0D1117` / `#161B22` / `#30363D` engineering UI with PR Header Chrome, 9-row GitHub Actions CI Checks bar + live Funnel Badge, dual-gutter Unified Diff Viewer, inline anchored review threads with Evidence Trace + Copy Patch + Feedback Loop, typed `rejection_category` filters on collapsed Dismissed Review Threads, Review History slide-over drawer, and Token/USD Cost telemetry.

---

## Tech Stack
- **Backend (`/backend`):** Python 3.11+ (tested on 3.14), FastAPI, Uvicorn, Pydantic v2, LangGraph (`StateGraph`), `langchain-google-genai`, `langchain-groq`, `pymongo`, `httpx`, Server-Sent Events (SSE).
- **AI & Memory:** Gemini (`gemini-helium`, `gemini-3.8-flash`), Groq (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`), MongoDB Atlas AI (`voyage-code-3` 1024-dim code embeddings), MongoDB Atlas (`reviews`, `dismissed_patterns`, `feedback`).
- **Frontend (`/frontend`):** React 19, Vite, TypeScript (`strict: true`, zero `any`), Tailwind CSS v4, Lucide React.
- **Evaluation (`/eval`):** 15-PR ground-truth 3-way ablation benchmark harness (`eval/benchmark.py`).

---

## Local Setup & Running

### 1. Environment Variables (System Env First)
SentinelPR reads directly from host OS environment variables first, with `.env` supported as an optional local fallback (`load_dotenv(override=False)`). See `backend/.env.example` for all supported variables:

- **LLM Keys:** `GEMINI_API_KEY` (default `GEMINI_MODEL=gemini-helium`, `GEMINI_FALLBACK_MODEL=gemini-3.8-flash`; deprecated `gemini-2.5-flash` is explicitly rejected), `GROQ_API_KEY`, `REVIEW_MODE=cross_model`.
- **MongoDB Atlas & Atlas AI:** `MONGODBCONNECTION` (or `MONGODB_URI`), `MONGODBAI` (or `VOYAGE_API_KEY`), `ENDPOINT=ai.mongodb.com`, `VOYAGE_MODEL=voyage-code-3`.
- **GitHub API:** `GITHUB_TOKEN` (for real PR browsing, full-file context, and optional PR review publishing).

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

Open `http://127.0.0.1:5173` in your browser to audit the **3 built-in Sample PRs**, browse **Real OSS PRs**, paste any public GitHub PR URL, or inspect persisted **Review History**.

### 4. Tests & 15-PR Ablation Benchmark
```powershell
# Offline backend unit + AST + memory + SSE tests
.\backend\.venv\Scripts\pytest.exe -v backend\tests\test_core.py

# Live 15-PR 3-way ablation benchmark (Without Critic vs Same-Model v1 vs Cross-Model + AST + Context v2)
.\backend\.venv\Scripts\python.exe -u eval\benchmark.py --suite all
```

---

## v2 Benchmark Results (15 Ground-Truth PRs · 3-Way Ablation)

Measured live via `eval/benchmark.py --suite all` across **15 ground-truth PR diffs** (14 planted defects across 10 buggy PRs + 5 clean/full-file-mitigated decoy PRs):

| Pipeline Mode | TP | FP | FN | Precision | Recall | F1 | FP Reduction | Avg Cost / PR | p50 Latency | p95 Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Without Critic (LLM only)** | 12 | 8 | 2 | 60.0% | 85.7% | 70.6% | — | $0.00055 | 8,746 ms | 48,420 ms |
| **Same-Model Critic (v1)** | 11 | 3 | 3 | **78.6%** | 78.6% | 78.6% | **62.5%** | $0.00095 | 12,856 ms | 30,890 ms |
| **Cross-Model + AST + Ctx (v2)** | **13** | 4 | **1** | 76.5% | **92.9%** | **83.9%** | **50.0%** | $0.00101 | 15,879 ms | **29,838 ms** |

### Key Measured Takeaways
- **+13.3 F1 gain over baseline (`70.6% → 83.9%`) and +5.3 F1 over v1 (`78.6% → 83.9%`):** Combining cross-model routing (Groq specialists → Gemini Critic) with deterministic AST checks pushed Recall to **92.9% (13/14 bugs caught, 1 miss)** while cutting False Positives by **50.0%** (`8 → 4 FP`).
- **Full-File Context Mitigation Verified (`eval-06-ctx-mitigated-coupon`):** Without Critic, the diff falsely triggered `REQUEST_CHANGES` (NoSQLi false positive). With full-file context attached, the Critic verified the upstream `validateStrictStringBody` middleware and approved cleanly (`0 FP, 1 dismissed`).
- **38.4% p95 Latency Improvement (`48.4s → 29.8s`):** Cross-model parallel fan-out + circuit-breaker failover lowered worst-case tail latency at an average measured cost of **$0.00101 per PR**.
- **100% Precision & Recall (`TP=1, FP=0, FN=0`)** across all 7 single-bug v2 context/OSS security & reliability PRs (SQLi repo, unbounded telemetry memory leak, missing admin auth guard, sync `fs.readFileSync` in async route, FastAPI path traversal, TypeScript optional config null dereference, and OAuth open redirect).

---

## API Reference
- `GET /health` — Backend status, active cross-model providers, MongoDB Atlas connection status, Voyage AI status, and indexed dismissed pattern count.
- `GET /samples` — Returns the 3 bundled Sample PRs.
- `GET /real-prs?repo=owner/repo` — Fetches live open Pull Requests from any public GitHub repository.
- `POST /review/stream` — Real-time Server-Sent Events stream for the 9-node LangGraph pipeline.
- `POST /review` — Synchronous JSON PR review returning a persisted `ReviewReport`.
- `GET /reviews` & `GET /reviews/{review_id}` — List and replay historical PR reviews stored in MongoDB Atlas.
- `POST /reviews/{review_id}/feedback` — Record `helpful` or `dismissed` feedback; dismissed alerts are embedded via `voyage-code-3` into MongoDB `dismissed_patterns`.
- `POST /reviews/{review_id}/publish-github` — Preview (`dry_run: true`) or publish (`dry_run: false`) verified inline suggestion comments directly onto a GitHub PR.

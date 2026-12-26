# AGENTS.md — Project Invariants

These rules apply across all backend, frontend, and evaluation code in this repository:

1. **LLM Model Policy:**
   - **Never** use deprecated `gemini-2.5-flash`.
   - Always default to `gemini-helium` via `GEMINI_API_KEY` (`LLM_PROVIDER=gemini`, `GEMINI_MODEL=gemini-helium`).
   - Configurable fallbacks: `GEMINI_FALLBACK_MODEL=gemini-3.8-flash` and Groq `llama-3.3-70b-versatile` (`GROQ_API_KEY`, `GROQ_MODEL`).

2. **Environment Variable Policy (Read System Env First):**
   - Always inspect host OS/system environment variables first (`GEMINI_API_KEY`, `GROQ_API_KEY`, `GITHUB_TOKEN`).
   - Load variables directly from `os.environ` with `.env` only as an optional local fallback (`load_dotenv(override=False)`).
   - Never auto-create `.env` or pause to ask for a key unless it is genuinely missing from the host OS environment.

3. **Structured Outputs & Fault Tolerance:**
   - Every LLM agent node (`security_agent`, `logic_bug_agent`, `performance_agent`, `adversarial_critic`) must return strict Pydantic v2 structured JSON outputs.
   - Wrap all agent and API calls in graceful error handling — a single agent failure, timeout, or API error must emit a structured error event and degrade cleanly, **never** crashing the FastAPI SSE stream.

4. **Domain-Authentic UI Design System (Strict Anti-"AI Slop" Rule):**
   - **BANNED:** Purple, violet, indigo, or neon gradients; glowing glassmorphism cards; robot/sparkle icons (`Bot`, `Sparkles`); generic chat-bubble layouts.
   - **Palette:** GitHub / Linear engineering dark workbench (`#0D1117` canvas, `#161B22` surface, `#30363D` 1px hairline borders, `#E6EDF3` primary text, `#8B949E` secondary text). Accents strictly from code semantics: diff green (`#238636` / `#3FB950`), diff red (`#DA3633` / `#F85149`), warning amber (`#D29922` / `#E3B341`), and neutral slate.
   - **Typography:** `Inter` for chrome + `JetBrains Mono` / `Fira Code` for code hunks, line numbers, commit hashes, branch pills, and latency badges.
   - **Micro-Details:** Authentic PR Header Chrome, dual-gutter Unified Diff Viewer, inline anchored review comment threads with GitHub-style "Suggested change" + 1-click Copy Patch, collapsed Critic Rejections as "Dismissed review threads", and a GitHub Actions CI Checks bar for live SSE progress.
   - Strict TypeScript (`strict: true`, zero `any`) and zero mock-only fake streaming — connect directly to `POST /review/stream`.

5. **Local Windows Dev Conventions:**
   - Always use the project virtual environment (`backend\.venv\Scripts\python.exe`, created with Python 3.14) — never install Python packages globally.
   - Invoke `npm.cmd` and `npx.cmd` in PowerShell when script execution policy blocks `npm.ps1`.

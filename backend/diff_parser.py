"""GitHub PR diff fetcher and unified diff parser with risk-ranked hunk prioritization and line accuracy."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

import httpx

from schemas import DiffHunk, DiffLine, ParsedFileDiff


class DiffParseError(Exception):
    """Raised when a PR URL cannot be fetched or a unified diff cannot be parsed."""


GITHUB_PR_REGEX = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<owner>[^/\s]+)/(?P<repo>[^/\s]+)/pull/(?P<number>\d+)(?:/.*)?$"
)
HUNK_HEADER_REGEX = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")

LOCKFILE_NAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "pipfile.lock",
        "cargo.lock",
        "composer.lock",
        "gemfile.lock",
        "go.sum",
        "uv.lock",
        "bun.lockb",
        "bun.lock",
    }
)

SKIPPED_DIR_PREFIXES = (
    "node_modules/",
    "dist/",
    "build/",
    "vendor/",
    ".next/",
    "coverage/",
)

BINARY_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".7z",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".otf",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".pyc",
        ".pyo",
        ".class",
        ".jar",
        ".bin",
        ".mp4",
        ".mp3",
        ".wav",
    }
)

LANGUAGE_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".cpp": "cpp",
    ".c": "c",
    ".h": "c",
    ".sql": "sql",
    ".sh": "bash",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".html": "html",
    ".css": "css",
    ".md": "markdown",
}

HIGH_RISK_PATH_TOKENS = (
    "auth",
    "security",
    "login",
    "token",
    "jwt",
    "session",
    "payment",
    "checkout",
    "billing",
    "webhook",
    "sql",
    "query",
    "db",
    "middleware",
    "routes",
    "api",
    "controller",
    "handler",
)

LOW_PRIORITY_PATH_TOKENS = (
    "test",
    "__tests__",
    ".spec.",
    ".test.",
    "docs/",
    "readme",
    "changelog",
    ".md",
    ".css",
    ".scss",
    "fixtures/",
    "mocks/",
)


def normalize_diff_path(path: str) -> str:
    """Normalize git diff paths by removing leading a/, b/, or ./ prefixes."""
    cleaned = path.strip().strip('"')
    for prefix in ("a/", "b/", "./"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
    return cleaned


def infer_language(path: str) -> str:
    ext = PurePosixPath(path.lower()).suffix
    return LANGUAGE_BY_EXT.get(ext, "text")


def compute_file_priority(path: str) -> int:
    """Rank source files by security/bug risk so token budgets trim tests/docs before core routes."""
    lower = normalize_diff_path(path).lower()
    if any(tok in lower for tok in LOW_PRIORITY_PATH_TOKENS):
        return 0
    if any(tok in lower for tok in HIGH_RISK_PATH_TOKENS):
        return 3
    if lower.startswith(("src/", "app/", "server/", "backend/", "services/", "lib/", "core/")):
        return 2
    return 1


def should_skip_file(path: str) -> bool:
    """Return True for lockfiles, minified bundles, sourcemaps, vendored dirs, and binaries."""
    normalized = normalize_diff_path(path)
    lower = normalized.lower()
    name = PurePosixPath(lower).name

    if name in LOCKFILE_NAMES:
        return True
    if any(lower.startswith(prefix) or f"/{prefix}" in lower for prefix in SKIPPED_DIR_PREFIXES):
        return True
    if lower.endswith((".min.js", ".min.css", ".bundle.js", ".chunk.js", ".map")):
        return True
    ext = PurePosixPath(lower).suffix
    if ext in BINARY_EXTENSIONS:
        return True
    return False


def parse_github_pr_url(url: str) -> tuple[str, str, int]:
    """Validate and extract (owner, repo, pr_number) from a GitHub PR URL."""
    match = GITHUB_PR_REGEX.match(url.strip())
    if not match:
        raise DiffParseError(
            "Invalid GitHub PR URL. Expected format: https://github.com/{owner}/{repo}/pull/{number}"
        )
    return match.group("owner"), match.group("repo"), int(match.group("number"))


async def fetch_github_pr_diff(pr_url: str, github_token: str = "") -> tuple[str, str]:
    """Fetch unified diff text and PR title for a public GitHub Pull Request."""
    owner, repo, number = parse_github_pr_url(pr_url)
    default_title = f"{owner}/{repo} #{number}"

    headers = {"User-Agent": "SentinelPR-CodeReviewer/2.0"}
    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        if github_token.strip():
            api_url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{number}"
            api_headers = {
                **headers,
                "Authorization": f"Bearer {github_token.strip()}",
                "Accept": "application/vnd.github.v3.diff",
            }
            try:
                resp = await client.get(api_url, headers=api_headers)
                if resp.status_code == 200 and resp.text.strip():
                    return resp.text, default_title
            except httpx.HTTPError:
                pass

        diff_url = f"https://github.com/{owner}/{repo}/pull/{number}.diff"
        try:
            resp = await client.get(diff_url, headers=headers)
        except httpx.TimeoutException as exc:
            raise DiffParseError(f"Timed out fetching PR diff from {diff_url}") from exc
        except httpx.HTTPError as exc:
            raise DiffParseError(f"Network error fetching PR diff: {exc}") from exc

        if resp.status_code == 404:
            raise DiffParseError(
                f"PR not found at {diff_url} (404). Make sure the repository is public or configure GITHUB_TOKEN."
            )
        if resp.status_code in (403, 429):
            raise DiffParseError(
                f"GitHub rate limited or blocked the request ({resp.status_code}). Configure GITHUB_TOKEN."
            )
        if resp.status_code >= 400:
            raise DiffParseError(f"GitHub returned HTTP {resp.status_code} when fetching {diff_url}.")

        diff_text = resp.text
        if not diff_text.strip():
            raise DiffParseError(f"PR {default_title} returned an empty diff.")
        return diff_text, default_title


def _split_diff_sections(raw_diff: str) -> list[list[str]]:
    """Split raw unified diff text into per-file sections."""
    lines = raw_diff.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    sections: list[list[str]] = []
    current: list[str] = []

    has_git_headers = any(line.startswith("diff --git ") for line in lines)

    for line in lines:
        if has_git_headers and line.startswith("diff --git "):
            if current:
                sections.append(current)
            current = [line]
        elif not has_git_headers and line.startswith("--- ") and current and any(
            l.startswith("@@ ") for l in current
        ):
            sections.append(current)
            current = [line]
        else:
            current.append(line)

    if current:
        sections.append(current)
    return sections


def _render_annotated_file_diff(path: str, hunks: list[DiffHunk]) -> str:
    """Render a file's hunks with explicit new-file line numbers so LLMs cite exact lines."""
    out: list[str] = [f"FILE: {path}"]
    for hunk in hunks:
        out.append(hunk.header)
        for dline in hunk.lines:
            if dline.line_type == "add" and dline.new_line_no is not None:
                out.append(f"+L{dline.new_line_no:<4} | {dline.content}")
            elif dline.line_type == "context" and dline.new_line_no is not None:
                out.append(f" L{dline.new_line_no:<4} | {dline.content}")
            else:
                out.append(f"-      | {dline.content}")
    return "\n".join(out)


def parse_unified_diff(
    raw_diff: str,
    max_chars: int = 48000,
) -> tuple[list[ParsedFileDiff], list[str], bool]:
    """
    Parse a unified diff string into structured ParsedFileDiff objects, prioritizing
    high-risk code files before applying the token character budget.
    """
    if not raw_diff or not raw_diff.strip():
        raise DiffParseError("Unified diff input is empty.")

    sections = _split_diff_sections(raw_diff)
    candidates: list[ParsedFileDiff] = []
    skipped_files: list[str] = []

    for section in sections:
        old_path: str | None = None
        new_path: str | None = None
        is_binary = False
        hunks: list[DiffHunk] = []
        current_hunk: DiffHunk | None = None
        curr_old = 0
        curr_new = 0
        additions = 0
        deletions = 0

        for line in section:
            if line.startswith("diff --git "):
                parts = line.split(" ")
                if len(parts) >= 4:
                    old_path = normalize_diff_path(parts[2])
                    new_path = normalize_diff_path(parts[3])
                continue

            if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
                is_binary = True
                continue

            if line.startswith("--- "):
                raw_old = line[4:].split("\t")[0].strip()
                if raw_old != "/dev/null":
                    old_path = normalize_diff_path(raw_old)
                continue

            if line.startswith("+++ "):
                raw_new = line[4:].split("\t")[0].strip()
                if raw_new != "/dev/null":
                    new_path = normalize_diff_path(raw_new)
                continue

            hunk_match = HUNK_HEADER_REGEX.match(line)
            if hunk_match:
                old_start = int(hunk_match.group(1))
                old_count = int(hunk_match.group(2) or "1")
                new_start = int(hunk_match.group(3))
                new_count = int(hunk_match.group(4) or "1")
                current_hunk = DiffHunk(
                    header=line,
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                    lines=[],
                )
                hunks.append(current_hunk)
                curr_old = old_start
                curr_new = new_start
                continue

            if current_hunk is None:
                continue

            if line.startswith("\\ No newline at end of file"):
                continue
            elif line.startswith("+"):
                current_hunk.lines.append(
                    DiffLine(
                        line_type="add",
                        old_line_no=None,
                        new_line_no=curr_new,
                        content=line[1:],
                    )
                )
                curr_new += 1
                additions += 1
            elif line.startswith("-"):
                current_hunk.lines.append(
                    DiffLine(
                        line_type="remove",
                        old_line_no=curr_old,
                        new_line_no=None,
                        content=line[1:],
                    )
                )
                curr_old += 1
                deletions += 1
            elif line.startswith(" "):
                current_hunk.lines.append(
                    DiffLine(
                        line_type="context",
                        old_line_no=curr_old,
                        new_line_no=curr_new,
                        content=line[1:],
                    )
                )
                curr_old += 1
                curr_new += 1

        target_path = new_path or old_path
        if not target_path:
            continue

        if is_binary or should_skip_file(target_path):
            skipped_files.append(target_path)
            continue

        if not hunks:
            continue

        annotated = _render_annotated_file_diff(target_path, hunks)
        candidates.append(
            ParsedFileDiff(
                path=target_path,
                old_path=old_path,
                language=infer_language(target_path),
                additions=additions,
                deletions=deletions,
                hunks=hunks,
                annotated_diff=annotated,
                priority=compute_file_priority(target_path),
            )
        )

    # Prioritize high-risk files when total size exceeds max_chars
    total_chars = sum(len(f.annotated_diff) for f in candidates)
    ordered = (
        sorted(candidates, key=lambda f: -f.priority)
        if total_chars > max_chars
        else candidates
    )

    parsed_files: list[ParsedFileDiff] = []
    truncated = False
    used_chars = 0

    for item in ordered:
        annotated = item.annotated_diff
        if used_chars + len(annotated) > max_chars:
            remaining = max_chars - used_chars
            if remaining > 400:
                kept_hunks: list[DiffHunk] = []
                for h in item.hunks:
                    candidate_text = _render_annotated_file_diff(item.path, kept_hunks + [h])
                    if len(candidate_text) <= remaining:
                        kept_hunks.append(h)
                    else:
                        break
                if kept_hunks:
                    kept_annotated = _render_annotated_file_diff(item.path, kept_hunks)
                    parsed_files.append(
                        ParsedFileDiff(
                            path=item.path,
                            old_path=item.old_path,
                            language=item.language,
                            additions=sum(
                                1 for h in kept_hunks for dl in h.lines if dl.line_type == "add"
                            ),
                            deletions=sum(
                                1 for h in kept_hunks for dl in h.lines if dl.line_type == "remove"
                            ),
                            hunks=kept_hunks,
                            annotated_diff=kept_annotated,
                            priority=item.priority,
                        )
                    )
                    used_chars += len(kept_annotated)
            truncated = True
            continue

        parsed_files.append(item)
        used_chars += len(annotated)

    return parsed_files, skipped_files, truncated


def format_diff_for_llm(files: list[ParsedFileDiff]) -> str:
    """Combine all annotated file diffs into a single prompt-ready block."""
    return "\n\n".join(f.annotated_diff for f in files)


def build_valid_lines_map(files: list[ParsedFileDiff]) -> dict[str, list[int]]:
    """Map normalized file path -> sorted list of all new_line_no values present in parsed hunks."""
    valid: dict[str, list[int]] = {}
    for file_diff in files:
        line_nums: set[int] = set()
        for hunk in file_diff.hunks:
            for dline in hunk.lines:
                if dline.new_line_no is not None:
                    line_nums.add(dline.new_line_no)
        valid[normalize_diff_path(file_diff.path)] = sorted(line_nums)
    return valid

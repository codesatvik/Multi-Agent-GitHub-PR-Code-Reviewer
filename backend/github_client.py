"""GitHub REST API client for PR metadata, full-file context, real PR browsing, and review publishing."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
import hashlib
import logging
from typing import Any

import httpx

from diff_parser import (
    DiffParseError,
    build_valid_lines_map,
    fetch_github_pr_diff,
    normalize_diff_path,
    parse_github_pr_url,
)
from schemas import ParsedFileDiff, PublishGitHubResponse, RealPRItem, ReviewReport

logger = logging.getLogger(__name__)

CURATED_REAL_REPOS = [
    "fastapi/fastapi",
    "expressjs/express",
    "encode/httpx",
    "pallets/flask",
]


@dataclass
class GitHubPRBundle:
    raw_diff: str
    pr_title: str
    pr_number: int
    repo_key: str
    branch_name: str
    base_branch: str
    commit_sha: str
    full_commit_sha: str
    pr_html_url: str
    extra_meta: dict[str, Any] = field(default_factory=dict)


def _gh_headers(github_token: str = "", accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "User-Agent": "SentinelPR-CodeReviewer/2.0",
        "Accept": accept,
    }
    if github_token.strip():
        headers["Authorization"] = f"Bearer {github_token.strip()}"
    return headers


async def fetch_github_pr_bundle(pr_url: str, github_token: str = "") -> GitHubPRBundle:
    """Fetch PR metadata + raw diff from GitHub REST API (falling back cleanly to .diff URL)."""
    owner, repo, number = parse_github_pr_url(pr_url)
    repo_key = f"{owner}/{repo}"
    canonical_url = f"https://github.com/{owner}/{repo}/pull/{number}"

    pr_title = f"{repo_key} #{number}"
    branch_name = f"pr/{number}"
    base_branch = "main"
    full_sha = ""

    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        try:
            meta_resp = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}/pulls/{number}",
                headers=_gh_headers(github_token),
            )
            if meta_resp.status_code == 200:
                meta = meta_resp.json()
                pr_title = str(meta.get("title") or pr_title)
                head = meta.get("head") or {}
                base = meta.get("base") or {}
                branch_name = str(head.get("ref") or branch_name)
                base_branch = str(base.get("ref") or base_branch)
                full_sha = str(head.get("sha") or "")
        except httpx.HTTPError as exc:
            logger.warning("GitHub PR metadata lookup skipped: %s", exc)

    raw_diff, _ = await fetch_github_pr_diff(pr_url, github_token=github_token)
    short_sha = (
        full_sha[:7]
        if full_sha
        else hashlib.sha256(raw_diff.encode("utf-8")).hexdigest()[:7]
    )
    return GitHubPRBundle(
        raw_diff=raw_diff,
        pr_title=pr_title,
        pr_number=number,
        repo_key=repo_key,
        branch_name=branch_name,
        base_branch=base_branch,
        commit_sha=short_sha,
        full_commit_sha=full_sha,
        pr_html_url=canonical_url,
    )


def _extract_surrounding_window(
    full_text: str,
    file_diff: ParsedFileDiff,
    window_lines: int = 35,
    max_chars: int = 8000,
) -> str:
    """Extract numbered surrounding lines around each modified hunk in a file."""
    all_lines = full_text.splitlines()
    if not all_lines:
        return ""
    ranges: list[tuple[int, int]] = []
    for hunk in file_diff.hunks:
        start = max(1, hunk.new_start - window_lines)
        end = min(len(all_lines), hunk.new_start + hunk.new_count + window_lines)
        if ranges and start <= ranges[-1][1] + 5:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))

    chunks: list[str] = []
    for start, end in ranges:
        snippet_lines = [
            f"L{ln:<4} | {all_lines[ln - 1]}"
            for ln in range(start, end + 1)
        ]
        chunks.append("\n".join(snippet_lines))

    joined = "\n...\n".join(chunks)
    return joined[:max_chars]


async def fetch_full_file_contexts(
    repo_key: str,
    ref_sha: str,
    files: list[ParsedFileDiff],
    github_token: str = "",
    max_files: int = 4,
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Fetch full file contents at `ref_sha` for the top priority modified files.

    Returns:
        (surrounding_snippets_by_file, raw_full_contents_by_file)
    """
    if not repo_key or "/" not in repo_key or not ref_sha or not files:
        return {}, {}

    snippets: dict[str, str] = {}
    raw_contents: dict[str, str] = {}
    targets = sorted(files, key=lambda f: -f.priority)[:max_files]

    async with httpx.AsyncClient(follow_redirects=True, timeout=12.0) as client:
        for file_diff in targets:
            url = f"https://api.github.com/repos/{repo_key}/contents/{file_diff.path}"
            try:
                resp = await client.get(
                    url,
                    params={"ref": ref_sha},
                    headers=_gh_headers(github_token),
                )
                if resp.status_code != 200:
                    continue
                payload = resp.json()
                encoded = payload.get("content")
                if not encoded or payload.get("encoding") != "base64":
                    continue
                decoded = base64.b64decode(encoded).decode("utf-8", errors="replace")
                if len(decoded) > 120_000:
                    continue
                raw_contents[file_diff.path] = decoded
                snippets[file_diff.path] = _extract_surrounding_window(decoded, file_diff)
            except Exception as exc:
                logger.warning("Full-file context fetch failed for %s: %s", file_diff.path, exc)

    return snippets, raw_contents


async def list_repo_pull_requests(
    repo: str,
    github_token: str = "",
    limit: int = 6,
) -> list[RealPRItem]:
    """Fetch recent open public pull requests from a GitHub repository (owner/repo)."""
    cleaned = repo.strip().strip("/")
    if cleaned.startswith("https://github.com/"):
        cleaned = cleaned[len("https://github.com/") :].strip("/")
    parts = cleaned.split("/")
    if len(parts) < 2:
        raise DiffParseError("Repository must be in 'owner/repo' format (e.g. fastapi/fastapi).")
    owner, repo_name = parts[0], parts[1]

    url = f"https://api.github.com/repos/{owner}/{repo_name}/pulls"
    async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
        try:
            resp = await client.get(
                url,
                params={
                    "state": "open",
                    "per_page": max(1, min(limit, 15)),
                    "sort": "updated",
                    "direction": "desc",
                },
                headers=_gh_headers(github_token),
            )
        except httpx.HTTPError as exc:
            raise DiffParseError(f"Failed to query GitHub PRs for {owner}/{repo_name}: {exc}") from exc

    if resp.status_code == 404:
        raise DiffParseError(f"Repository '{owner}/{repo_name}' not found on GitHub.")
    if resp.status_code in (403, 429):
        raise DiffParseError("GitHub API rate limit reached. Ensure GITHUB_TOKEN is configured.")
    if resp.status_code >= 400:
        raise DiffParseError(f"GitHub API returned HTTP {resp.status_code} for {owner}/{repo_name}.")

    items: list[RealPRItem] = []
    for pr in resp.json():
        user = pr.get("user") or {}
        head = pr.get("head") or {}
        base = pr.get("base") or {}
        labels = [str(lbl.get("name", "")) for lbl in (pr.get("labels") or []) if lbl.get("name")]
        items.append(
            RealPRItem(
                repo=f"{owner}/{repo_name}",
                number=int(pr["number"]),
                title=str(pr.get("title") or f"PR #{pr['number']}"),
                url=str(pr.get("html_url") or f"https://github.com/{owner}/{repo_name}/pull/{pr['number']}"),
                author=str(user.get("login") or "unknown"),
                branch=str(head.get("ref") or "feature"),
                base_branch=str(base.get("ref") or "main"),
                updated_at=str(pr.get("updated_at") or ""),
                labels=labels[:4],
            )
        )
    return items


def build_github_review_payload(
    report: ReviewReport,
    event_override: str | None = None,
) -> dict[str, Any]:
    """Build an official GitHub Pull Request Review API payload with inline suggestion blocks."""
    valid_lines_map = build_valid_lines_map(report.files)
    comments: list[dict[str, Any]] = []

    for f in report.verified_findings:
        norm_path = normalize_diff_path(f.file)
        valid_lines = valid_lines_map.get(norm_path) or []
        anchor_line = f.line_end if f.line_end in valid_lines else (
            f.line_start if f.line_start in valid_lines else (valid_lines[0] if valid_lines else None)
        )
        if anchor_line is None:
            continue

        body_parts = [
            f"**[{f.severity}] {f.title}** (`{f.agent}` · Confidence {f.confidence}%)",
            "",
            f.explanation,
        ]
        if f.evidence_trace:
            body_parts.extend(["", f"**Evidence trace:** `{f.evidence_trace}`"])
        if f.after_code.strip():
            body_parts.extend(["", "```suggestion", f.after_code.strip(), "```"])
        elif f.suggested_fix.strip():
            body_parts.extend(["", f"**Suggested fix:** {f.suggested_fix.strip()}"])

        comments.append(
            {
                "path": norm_path,
                "line": anchor_line,
                "side": "RIGHT",
                "body": "\n".join(body_parts),
            }
        )

    if event_override in ("COMMENT", "REQUEST_CHANGES"):
        gh_event = event_override
    elif report.merge_recommendation in ("BLOCK", "REQUEST_CHANGES") and comments:
        gh_event = "REQUEST_CHANGES"
    else:
        gh_event = "COMMENT"

    review_body = (
        f"### SentinelPR Multi-Agent Review (`{report.merge_recommendation}` · Risk {report.risk_score}/100)\n\n"
        f"{report.summary}\n\n"
        f"- Funnel: `{report.funnel.raw_findings_count}` Raw → `{report.funnel.rejected_count}` Dismissed by Adversarial Critic → `{report.funnel.verified_count}` Verified\n"
        f"- Routing: `{report.review_mode}`"
    )

    return {
        "event": gh_event,
        "body": review_body,
        "comments": comments,
    }


async def publish_github_pr_review(
    report: ReviewReport,
    github_token: str,
    dry_run: bool = True,
    event_override: str | None = None,
) -> PublishGitHubResponse:
    """Preview (dry_run=True) or post (dry_run=False) verified review comments to GitHub PR."""
    pr_url = report.pr_html_url or (report.pr_source if report.pr_source.startswith("http") else "")
    payload = build_github_review_payload(report, event_override=event_override)

    if dry_run:
        return PublishGitHubResponse(
            dry_run=True,
            posted=False,
            pr_url=pr_url or f"sample://{report.pr_source}",
            review_url=None,
            event=payload["event"],
            comments_count=len(payload["comments"]),
            payload_preview=payload,
        )

    if not pr_url or not pr_url.startswith("http"):
        raise DiffParseError("Only real GitHub PR reviews can be published directly to GitHub.")
    if not github_token.strip():
        raise DiffParseError("GITHUB_TOKEN is required to publish a review to GitHub.")

    owner, repo, number = parse_github_pr_url(pr_url)
    api_url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{number}/reviews"

    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        resp = await client.post(
            api_url,
            headers=_gh_headers(github_token),
            json=payload,
        )

    if resp.status_code >= 400:
        raise DiffParseError(
            f"GitHub rejected review publish (HTTP {resp.status_code}): {resp.text[:250]}"
        )

    data = resp.json()
    return PublishGitHubResponse(
        dry_run=False,
        posted=True,
        pr_url=pr_url,
        review_url=data.get("html_url"),
        event=payload["event"],
        comments_count=len(payload["comments"]),
        payload_preview=payload,
    )

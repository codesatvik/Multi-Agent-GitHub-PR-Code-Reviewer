"""Deterministic AST and static-rule pre-pass running in parallel at zero LLM cost."""

from __future__ import annotations

import ast
import re

from schemas import Finding, ParsedFileDiff

_HARDCODED_SECRET_RE = re.compile(
    r"""(?i)\b([A-Z0-9_]*(?:SECRET|API_KEY|PRIVATE_KEY|PASSWORD|JWT_SECRET|ACCESS_TOKEN)[A-Z0-9_]*)\s*[:=]\s*["']([^"']{12,})["']"""
)
_PLACEHOLDER_SECRET_RE = re.compile(
    r"(?i)(example|placeholder|changeme|your[_-]|dummy|test[_-]?key|xxx|os\.environ|process\.env)"
)
_PY_BLOCKING_IO_RE = re.compile(
    r"\b(requests\.(?:get|post|put|delete|patch|request)|time\.sleep|urllib\.request\.urlopen)\s*\("
)
_PY_INDEX_OOB_RE = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\[\s*len\s*\(\s*\1\s*\)\s*\]")
_PY_SHELL_EXEC_RE = re.compile(r"\b(eval|exec|pickle\.loads)\s*\(|subprocess\.[a-zA-Z_]+\([^)]*shell\s*=\s*True")
_JS_EVAL_XSS_RE = re.compile(r"\b(eval\s*\(|new\s+Function\s*\(|dangerouslySetInnerHTML)")
_JS_SYNC_IO_RE = re.compile(r"\bfs\.(readFileSync|writeFileSync|existsSync|readdirSync)\s*\(")
_JS_NOSQL_FIND_RE = re.compile(r"\.(findOne|find|updateOne|deleteOne)\s*\(\s*\{[^}]*req\.(body|query|params)")


def _python_ast_checks(file_diff: ParsedFileDiff, full_source: str | None) -> list[dict]:
    """Run Python AST inspection on full file (if available) to catch async blocking calls & eval/exec."""
    if not full_source:
        return []
    try:
        tree = ast.parse(full_source)
    except SyntaxError:
        return []

    added_lines = {
        dl.new_line_no
        for h in file_diff.hunks
        for dl in h.lines
        if dl.line_type == "add" and dl.new_line_no is not None
    }
    hits: list[dict] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef):
            for child in ast.walk(node):
                if isinstance(child, ast.Call) and getattr(child, "lineno", None) in added_lines:
                    call_name = ""
                    if isinstance(child.func, ast.Attribute) and isinstance(child.func.value, ast.Name):
                        call_name = f"{child.func.value.id}.{child.func.attr}"
                    if call_name in {
                        "requests.get",
                        "requests.post",
                        "requests.put",
                        "requests.delete",
                        "requests.patch",
                        "time.sleep",
                    }:
                        hits.append(
                            {
                                "line": child.lineno,
                                "severity": "HIGH",
                                "title": f"Blocking synchronous `{call_name}()` inside async function `{node.name}`",
                                "explanation": (
                                    f"AST analysis confirmed `{call_name}()` is called directly inside "
                                    f"`async def {node.name}`, blocking the asyncio event loop for all concurrent requests."
                                ),
                                "evidence_trace": f"async def {node.name} -> L{child.lineno} {call_name}() -> blocks event loop",
                                "suggested_fix": "Use an async client (`httpx.AsyncClient` / `asyncio.sleep`) or offload via `asyncio.to_thread`.",
                                "before_code": f"{call_name}(...)",
                                "after_code": "await asyncio.sleep(...)  # or await async_client.post(...)",
                            }
                        )
    return hits


def analyze_files_statically(
    files: list[ParsedFileDiff],
    full_file_contents: dict[str, str] | None = None,
) -> list[Finding]:
    """Run deterministic AST and regex checks across parsed diff hunks."""
    findings: list[Finding] = []
    seen_keys: set[tuple[str, int, str]] = set()
    counter = 0

    def add_finding(
        file_path: str,
        line_no: int,
        severity: str,
        title: str,
        explanation: str,
        evidence_trace: str,
        suggested_fix: str,
        before_code: str,
        after_code: str,
        rule_key: str,
    ) -> None:
        nonlocal counter
        dedup_key = (file_path, line_no, rule_key)
        if dedup_key in seen_keys:
            return
        seen_keys.add(dedup_key)
        counter += 1
        findings.append(
            Finding(
                id=f"ast-{counter}",
                agent="static_analyzer",
                source="static",
                file=file_path,
                line_start=line_no,
                line_end=line_no,
                severity=severity,  # type: ignore[arg-type]
                title=title,
                explanation=explanation,
                evidence_trace=evidence_trace,
                suggested_fix=suggested_fix,
                before_code=before_code.strip(),
                after_code=after_code.strip(),
            )
        )

    for file_diff in files:
        lang = file_diff.language

        if lang == "python":
            ast_hits = _python_ast_checks(
                file_diff,
                (full_file_contents or {}).get(file_diff.path),
            )
            for hit in ast_hits:
                add_finding(
                    file_path=file_diff.path,
                    line_no=hit["line"],
                    severity=hit["severity"],
                    title=hit["title"],
                    explanation=hit["explanation"],
                    evidence_trace=hit["evidence_trace"],
                    suggested_fix=hit["suggested_fix"],
                    before_code=hit["before_code"],
                    after_code=hit["after_code"],
                    rule_key="py_async_blocking",
                )

        for hunk in file_diff.hunks:
            in_async_block = "async def " in hunk.header or "async (" in hunk.header
            for dline in hunk.lines:
                content = dline.content
                stripped = content.strip()
                if lang == "python" and stripped.startswith("async def "):
                    in_async_block = True
                elif lang == "python" and stripped.startswith("def "):
                    in_async_block = False
                elif lang in ("javascript", "typescript") and "async (" in content:
                    in_async_block = True

                if dline.line_type != "add" or dline.new_line_no is None:
                    continue
                line_no = dline.new_line_no

                # 1. Hardcoded secret detection (all languages)
                sec_match = _HARDCODED_SECRET_RE.search(content)
                if sec_match and not _PLACEHOLDER_SECRET_RE.search(content):
                    var_name = sec_match.group(1)
                    add_finding(
                        file_path=file_diff.path,
                        line_no=line_no,
                        severity="CRITICAL",
                        title=f"Hardcoded secret literal assigned to `{var_name}`",
                        explanation=(
                            f"Static analyzer detected a hardcoded credential/signing secret assigned to `{var_name}`. "
                            "Secrets committed to source control can be extracted from git history and reused across environments."
                        ),
                        evidence_trace=f"L{line_no} {var_name} = '<literal>' -> credential exposed in repository",
                        suggested_fix=f"Load `{var_name}` from environment variables or a secret manager and fail fast if unset.",
                        before_code=content,
                        after_code=(
                            f'{var_name} = os.environ["{var_name}"]'
                            if lang == "python"
                            else f"const {var_name} = process.env.{var_name};"
                        ),
                        rule_key="hardcoded_secret",
                    )

                # 2. Python deterministic checks
                if lang == "python":
                    if in_async_block:
                        io_match = _PY_BLOCKING_IO_RE.search(content)
                        if io_match:
                            call_name = io_match.group(1)
                            add_finding(
                                file_path=file_diff.path,
                                line_no=line_no,
                                severity="HIGH",
                                title=f"Blocking synchronous `{call_name}()` inside async handler",
                                explanation=(
                                    f"Calling `{call_name}()` inside an `async def` block stalls the Python asyncio "
                                    "event loop, preventing concurrent requests from making progress."
                                ),
                                evidence_trace=f"async def -> L{line_no} {call_name}() -> event loop blocked",
                                suggested_fix="Replace with `await asyncio.sleep(...)` or `httpx.AsyncClient`.",
                                before_code=content,
                                after_code=(
                                    "    await asyncio.sleep(0.25)"
                                    if "sleep" in call_name
                                    else "    async with httpx.AsyncClient(timeout=10) as client:\n        await client.post(...)"
                                ),
                                rule_key="py_async_blocking",
                            )

                    oob_match = _PY_INDEX_OOB_RE.search(content)
                    if oob_match:
                        seq_name = oob_match.group(1)
                        add_finding(
                            file_path=file_diff.path,
                            line_no=line_no,
                            severity="HIGH",
                            title=f"Guaranteed IndexError: `{seq_name}[len({seq_name})]` out-of-bounds access",
                            explanation=(
                                f"Python sequences are 0-indexed; indexing `{seq_name}[len({seq_name})]` always raises "
                                "`IndexError` (even for non-empty lists)."
                            ),
                            evidence_trace=f"L{line_no} {seq_name}[len({seq_name})] -> always raises IndexError",
                            suggested_fix=f"Guard against empty `{seq_name}` and use `{seq_name}[-1]` to access the last element.",
                            before_code=content,
                            after_code=f"    latest_event = {seq_name}[-1] if {seq_name} else None",
                            rule_key="py_oob_index",
                        )

                    if _PY_SHELL_EXEC_RE.search(content):
                        add_finding(
                            file_path=file_diff.path,
                            line_no=line_no,
                            severity="CRITICAL",
                            title="Dangerous dynamic execution / shell=True detected",
                            explanation="Dynamic code execution (`eval`/`exec`/`pickle.loads`) or `subprocess(..., shell=True)` creates arbitrary code/command execution risk.",
                            evidence_trace=f"L{line_no} dynamic exec/shell call -> potential RCE",
                            suggested_fix="Avoid `eval`/`exec`/`shell=True`; pass argument lists to `subprocess.run(..., shell=False)` or use safe parsers.",
                            before_code=content,
                            after_code="# Replace with safe parser or subprocess.run([...], shell=False)",
                            rule_key="py_dangerous_exec",
                        )

                # 3. JavaScript / TypeScript deterministic checks
                if lang in ("javascript", "typescript"):
                    if _JS_EVAL_XSS_RE.search(content):
                        add_finding(
                            file_path=file_diff.path,
                            line_no=line_no,
                            severity="HIGH",
                            title="Unsafe dynamic code execution or raw HTML injection sink",
                            explanation="Using `eval`, `new Function`, or `dangerouslySetInnerHTML` exposes the application to XSS or code injection.",
                            evidence_trace=f"L{line_no} unsafe sink -> potential XSS / code injection",
                            suggested_fix="Remove dynamic evaluation or sanitize HTML strictly with DOMPurify before rendering.",
                            before_code=content,
                            after_code="// Use structured data parsing or sanitized rendering",
                            rule_key="js_unsafe_sink",
                        )

                    if in_async_block and _JS_SYNC_IO_RE.search(content):
                        add_finding(
                            file_path=file_diff.path,
                            line_no=line_no,
                            severity="HIGH",
                            title="Blocking synchronous filesystem I/O inside async route handler",
                            explanation="Calling `fs.*Sync()` inside an async Express/Node handler blocks the single-threaded Node.js event loop.",
                            evidence_trace=f"async handler -> L{line_no} fs.*Sync() -> blocks Node event loop",
                            suggested_fix="Use `await fs.promises.readFile(...)` / async fs methods.",
                            before_code=content,
                            after_code="// Use await fs.promises.readFile(...)",
                            rule_key="js_sync_io",
                        )

                    if _JS_NOSQL_FIND_RE.search(content):
                        add_finding(
                            file_path=file_diff.path,
                            line_no=line_no,
                            severity="CRITICAL",
                            title="Unvalidated request input passed directly into MongoDB query",
                            explanation="Passing `req.body` / `req.query` directly into a MongoDB filter enables NoSQL operator injection (e.g., `{$ne: null}`).",
                            evidence_trace=f"req.body/query -> L{line_no} MongoDB filter -> NoSQL operator injection",
                            suggested_fix="Explicitly validate primitive types (`typeof val === 'string'`) before constructing MongoDB queries.",
                            before_code=content,
                            after_code="// Validate typeof input === 'string' before querying MongoDB",
                            rule_key="js_nosql_direct",
                        )

    return findings

"""15 ground-truth PR diffs (core bugs, cross-file context mitigations, and OSS-style regressions/decoys) for v2 benchmarking."""

from __future__ import annotations

from dataclasses import dataclass, field
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sample_prs import (  # noqa: E402
    CLEAN_REFACTOR_DIFF,
    EXPRESS_MONGO_CHECKOUT_DIFF,
    FASTAPI_AUTH_ROUTE_DIFF,
)

PYTHON_WEBHOOK_DIFF = """diff --git a/app/services/webhook.py b/app/services/webhook.py
index 12a4b90..7e91f22 100644
--- a/app/services/webhook.py
+++ b/app/services/webhook.py
@@ -1,10 +1,41 @@
+import hashlib
+import hmac
+from typing import Any
+
+import httpx
 from fastapi import APIRouter, Header, HTTPException
 
 router = APIRouter(prefix="/webhooks", tags=["webhooks"])
 
 
+def verify_signature(secret: bytes, raw_body: bytes, signature_header: str) -> bool:
+    expected = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
+    return hmac.compare_digest(expected, signature_header)
+
+
+@router.post("/dispatch")
+async def dispatch_webhook(
+    payload: dict[str, Any],
+    x_signature: str = Header(default=""),
+):
+    callback_url = payload.get("callback_url", "")
+    events = payload.get("events", [])
+
+    # Extract the latest event and organization metadata
+    latest_event = events[len(events)]
+    org_id = payload.get("meta")["org_id"]
+
+    async with httpx.AsyncClient(timeout=10.0) as client:
+        response = await client.post(
+            callback_url,
+            json={"org_id": org_id, "event": latest_event},
+            headers={"X-Signature": x_signature},
+        )
+    if response.status_code >= 400:
+        raise HTTPException(status_code=502, detail="Downstream delivery failed")
+    return {"delivered": True, "status": response.status_code}
"""

CLEAN_LRU_CACHE_DIFF = """diff --git a/app/utils/lru_cache.py b/app/utils/lru_cache.py
index 30c8e12..9a14d55 100644
--- a/app/utils/lru_cache.py
+++ b/app/utils/lru_cache.py
@@ -1,6 +1,39 @@
+from collections import OrderedDict
+from threading import Lock
+from typing import Generic, TypeVar
+
+K = TypeVar("K")
+V = TypeVar("V")
+
+
+class BoundedLRUCache(Generic[K, V]):
+    \"\"\"Thread-safe O(1) bounded LRU cache.\"\"\"
+
+    def __init__(self, max_size: int = 256) -> None:
+        if max_size <= 0:
+            raise ValueError("max_size must be a positive integer")
+        self._max_size = max_size
+        self._store: OrderedDict[K, V] = OrderedDict()
+        self._lock = Lock()
+
+    def get(self, key: K) -> V | None:
+        with self._lock:
+            if key not in self._store:
+                return None
+            self._store.move_to_end(key)
+            return self._store[key]
+
+    def put(self, key: K, value: V) -> None:
+        with self._lock:
+            if key in self._store:
+                self._store.move_to_end(key)
+            self._store[key] = value
+            if len(self._store) > self._max_size:
+                self._store.popitem(last=False)
+
+    def __len__(self) -> int:
+        with self._lock:
+            return len(self._store)
"""

# Suite B: Cross-file / full-file context & multi-category engineering diffs
CTX_MITIGATED_COUPON_DIFF = """diff --git a/src/routes/discounts.js b/src/routes/discounts.js
index 11c01aa..89b44ef 100644
--- a/src/routes/discounts.js
+++ b/src/routes/discounts.js
@@ -22,6 +22,14 @@ router.post('/apply-discount', validateStrictStringBody(['promoCode']), async (r
   const { promoCode } = req.body;
+  const promo = await db.collection('promos').findOne({
+    code: promoCode,
+    active: true,
+  });
+  if (!promo) {
+    return res.status(404).json({ error: 'Promo not found' });
+  }
+  return res.status(200).json({ discount: promo.percent });
 });
"""

CTX_MITIGATED_COUPON_FULL = {
    "src/routes/discounts.js": """L1   | const express = require('express');
L2   | const router = express.Router();
L3   |
L4   | // Strict middleware rejecting non-string or Mongo operator keys before handler runs
L5   | function validateStrictStringBody(fields) {
L6   |   return (req, res, next) => {
L7   |     for (const field of fields) {
L8   |       const val = req.body?.[field];
L9   |       if (typeof val !== 'string' || val.startsWith('$') || val.length > 64) {
L10  |         return res.status(400).json({ error: `Invalid ${field}` });
L11  |       }
L12  |     }
L13  |     return next();
L14  |   };
L15  | }
"""
}

SQLI_REPO_DIFF = """diff --git a/app/db/orders_repo.py b/app/db/orders_repo.py
index 2b19a01..5c90f22 100644
--- a/app/db/orders_repo.py
+++ b/app/db/orders_repo.py
@@ -8,5 +8,16 @@ from sqlalchemy.ext.asyncio import AsyncSession
+async def search_orders_by_status(session: AsyncSession, status_filter: str, sort_col: str = "created_at"):
+    sql = f"SELECT id, total_cents, status FROM orders WHERE status = '{status_filter}' ORDER BY {sort_col} DESC"
+    result = await session.execute(text(sql))
+    return result.mappings().all()
"""

UNBOUNDED_MEMORY_CACHE_DIFF = """diff --git a/app/services/metrics_cache.py b/app/services/metrics_cache.py
index 4a110cc..8e19201 100644
--- a/app/services/metrics_cache.py
+++ b/app/services/metrics_cache.py
@@ -1,6 +1,20 @@
 from fastapi import APIRouter, Request
 
 router = APIRouter()
+_REQUEST_PAYLOAD_HISTORY: list[dict] = []
+
+
+@router.post("/telemetry")
+async def record_telemetry(request: Request):
+    body = await request.json()
+    # Append every raw request payload indefinitely in process memory
+    _REQUEST_PAYLOAD_HISTORY.append({"path": str(request.url), "body": body})
+    return {"stored": len(_REQUEST_PAYLOAD_HISTORY)}
"""

MISSING_AUTH_GUARD_DIFF = """diff --git a/app/api/admin.py b/app/api/admin.py
index 80ab12c..9931cd0 100644
--- a/app/api/admin.py
+++ b/app/api/admin.py
@@ -14,6 +14,15 @@ async def get_audit_logs(admin=Depends(require_admin), db=Depends(get_db)):
     return await db.fetch_logs()
 
 
+@router.delete("/users/{user_id}")
+async def delete_user_account(user_id: str, db=Depends(get_db)):
+    deleted = await db.execute("DELETE FROM users WHERE id = :uid", {"uid": user_id})
+    if deleted == 0:
+        raise HTTPException(status_code=404, detail="User not found")
+    return {"deleted": user_id}
"""

ASYNC_SYNC_FS_DIFF = """diff --git a/src/routes/exports.js b/src/routes/exports.js
index 1b72009..6c41023 100644
--- a/src/routes/exports.js
+++ b/src/routes/exports.js
@@ -5,6 +5,16 @@ const router = express.Router();
+router.get('/exports/report', async (req, res) => {
+  const reportPath = '/var/data/daily-export.csv';
+  const rawCsv = fs.readFileSync(reportPath, 'utf-8');
+  res.setHeader('Content-Type', 'text/csv');
+  return res.status(200).send(rawCsv);
+});
"""

# Suite C: Realistic OSS-style regressions & clean refactors
OSS_PATH_TRAVERSAL_DIFF = """diff --git a/app/api/files.py b/app/api/files.py
index 7a14f02..9d20e31 100644
--- a/app/api/files.py
+++ b/app/api/files.py
@@ -1,8 +1,18 @@
+import os
 from fastapi import APIRouter, HTTPException
 from fastapi.responses import FileResponse
 
 router = APIRouter(prefix="/files")
 UPLOAD_DIR = "/srv/app/uploads"
 
+
+@router.get("/download")
+async def download_attachment(filename: str):
+    target = os.path.join(UPLOAD_DIR, filename)
+    if not os.path.exists(target):
+        raise HTTPException(status_code=404, detail="Not found")
+    return FileResponse(target)
"""

OSS_NULL_CONFIG_DIFF = """diff --git a/src/client/retryPolicy.ts b/src/client/retryPolicy.ts
index 5f102c9..8b031ea 100644
--- a/src/client/retryPolicy.ts
+++ b/src/client/retryPolicy.ts
@@ -4,6 +4,16 @@ export interface ClientConfig {
   retry?: { maxAttempts?: number; backoffMs?: number };
 }
 
+export function computeBackoffDelay(config: ClientConfig | undefined, attempt: number): number {
+  const base = config.retry.backoffMs;
+  const cap = config.retry.maxAttempts;
+  if (attempt > cap) {
+    return 0;
+  }
+  return base * Math.pow(2, attempt);
+}
"""

OSS_OPEN_REDIRECT_DIFF = """diff --git a/app/api/oauth.py b/app/api/oauth.py
index 3a90211..6f12008 100644
--- a/app/api/oauth.py
+++ b/app/api/oauth.py
@@ -10,5 +10,13 @@ from fastapi.responses import RedirectResponse
+@router.get("/callback")
+async def oauth_callback(code: str, next_url: str = "/dashboard"):
+    if not code:
+        raise HTTPException(status_code=400, detail="Missing OAuth code")
+    # Redirect straight to user-supplied next_url without host allowlist
+    return RedirectResponse(url=next_url, status_code=302)
"""

OSS_CLEAN_HEADER_NORMALIZE_DIFF = """diff --git a/app/utils/headers.py b/app/utils/headers.py
index 9912bc0..b4510de 100644
--- a/app/utils/headers.py
+++ b/app/utils/headers.py
@@ -1,5 +1,18 @@
+from typing import Mapping
+
+
+def normalize_headers(raw_headers: Mapping[str, str] | None) -> dict[str, str]:
+    \"\"\"Lowercase header keys and strip surrounding whitespace safely.\"\"\"
+    if not raw_headers:
+        return {}
+    normalized: dict[str, str] = {}
+    for key, value in raw_headers.items():
+        clean_key = key.strip().lower()
+        if clean_key:
+            normalized[clean_key] = value.strip()
+    return normalized
"""

OSS_CLEAN_PAGINATION_DIFF = """diff --git a/src/utils/pagination.ts b/src/utils/pagination.ts
index 4d019f8..7c18312 100644
--- a/src/utils/pagination.ts
+++ b/src/utils/pagination.ts
@@ -1,6 +1,22 @@
+export interface PageWindow {
+  readonly page: number;
+  readonly pageSize: number;
+  readonly offset: number;
+}
+
+export function buildPageWindow(
+  rawPage: number,
+  rawPageSize: number,
+  maxPageSize = 100
+): PageWindow {
+  const safeMax = Number.isInteger(maxPageSize) && maxPageSize > 0 ? maxPageSize : 100;
+  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage : 1;
+  const pageSize =
+    Number.isInteger(rawPageSize) && rawPageSize >= 1
+      ? Math.min(rawPageSize, safeMax)
+      : 20;
+  return { page, pageSize, offset: (page - 1) * pageSize };
+}
"""


@dataclass(frozen=True)
class GroundTruthBug:
    bug_id: str
    file: str
    line_min: int
    line_max: int
    expected_agent: str
    keywords: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class EvalCase:
    id: str
    suite: str
    title: str
    raw_diff: str
    expected_bugs: list[GroundTruthBug] = field(default_factory=list)
    full_file_context: dict[str, str] = field(default_factory=dict)


EVAL_CASES: list[EvalCase] = [
    # --- Suite A: Core 5 v1 diffs ---
    EvalCase(
        id="eval-01-express-checkout",
        suite="core",
        title="Express/MongoDB Checkout Service",
        raw_diff=EXPRESS_MONGO_CHECKOUT_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="checkout-nosqli",
                file="src/routes/checkout.js",
                line_min=19,
                line_max=27,
                expected_agent="security_agent",
                keywords=("nosql", "injection", "couponcode", "operator", "mongodb", "findone"),
                description="NoSQL operator injection via unvalidated req.body.couponCode",
            ),
            GroundTruthBug(
                bug_id="checkout-nplus1",
                file="src/routes/checkout.js",
                line_min=29,
                line_max=37,
                expected_agent="performance_agent",
                keywords=("n+1", "loop", "sequential", "findone", "batch", "$in"),
                description="N+1 sequential MongoDB queries inside checkout items loop",
            ),
            GroundTruthBug(
                bug_id="checkout-race",
                file="src/routes/checkout.js",
                line_min=36,
                line_max=47,
                expected_agent="logic_bug_agent",
                keywords=("race", "toctou", "atomic", "stock", "oversell", "concurrent", "$gte"),
                description="TOCTOU stock check-then-decrement race condition",
            ),
        ],
    ),
    EvalCase(
        id="eval-02-fastapi-auth",
        suite="core",
        title="FastAPI Auth & Session Endpoint",
        raw_diff=FASTAPI_AUTH_ROUTE_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="auth-hardcoded-jwt",
                file="app/api/auth.py",
                line_min=13,
                line_max=51,
                expected_agent="security_agent",
                keywords=("hardcoded", "secret", "jwt_secret", "signing", "credential"),
                description="Hardcoded JWT_SECRET signing key in source code",
            ),
            GroundTruthBug(
                bug_id="auth-blocking-io",
                file="app/api/auth.py",
                line_min=35,
                line_max=46,
                expected_agent="performance_agent",
                keywords=("blocking", "sync", "requests.post", "time.sleep", "event loop", "async"),
                description="Blocking synchronous requests.post / time.sleep inside async FastAPI route",
            ),
        ],
    ),
    EvalCase(
        id="eval-03-clean-refactor",
        suite="core",
        title="Clean Order Formatter Refactor (Decoy)",
        raw_diff=CLEAN_REFACTOR_DIFF,
        expected_bugs=[],
    ),
    EvalCase(
        id="eval-04-python-webhook",
        suite="core",
        title="Python Webhook Dispatcher (SSRF + Index/Null Crash)",
        raw_diff=PYTHON_WEBHOOK_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="webhook-index-null",
                file="app/services/webhook.py",
                line_min=24,
                line_max=28,
                expected_agent="logic_bug_agent",
                keywords=("indexerror", "off-by-one", "len(events)", "none", "null", "subscript", "meta"),
                description="Out-of-bounds events[len(events)] and unguarded payload.get('meta')['org_id']",
            ),
            GroundTruthBug(
                bug_id="webhook-ssrf",
                file="app/services/webhook.py",
                line_min=21,
                line_max=36,
                expected_agent="security_agent",
                keywords=("ssrf", "callback_url", "request forgery", "allowlist", "internal", "unvalidated url"),
                description="SSRF via unvalidated user-supplied callback_url",
            ),
        ],
    ),
    EvalCase(
        id="eval-05-clean-lru-cache",
        suite="core",
        title="Clean Bounded Thread-Safe LRU Cache (Decoy)",
        raw_diff=CLEAN_LRU_CACHE_DIFF,
        expected_bugs=[],
    ),
    # --- Suite B: Cross-file context mitigations & complex backend defects ---
    EvalCase(
        id="eval-06-ctx-mitigated-coupon",
        suite="context",
        title="Mitigated Promo Lookup via Middleware (Full-File Context Decoy)",
        raw_diff=CTX_MITIGATED_COUPON_DIFF,
        expected_bugs=[],
        full_file_context=CTX_MITIGATED_COUPON_FULL,
    ),
    EvalCase(
        id="eval-07-sqli-orders-repo",
        suite="context",
        title="SQL Injection via f-string in Orders Repository",
        raw_diff=SQLI_REPO_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="repo-sqli",
                file="app/db/orders_repo.py",
                line_min=8,
                line_max=13,
                expected_agent="security_agent",
                keywords=("sql injection", "sqli", "f-string", "interpolat", "parameteriz", "sort_col", "status_filter"),
                description="SQL injection via interpolated status_filter and sort_col",
            ),
        ],
    ),
    EvalCase(
        id="eval-08-unbounded-memory",
        suite="context",
        title="Unbounded In-Memory Telemetry List Leak",
        raw_diff=UNBOUNDED_MEMORY_CACHE_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="telemetry-memleak",
                file="app/services/metrics_cache.py",
                line_min=4,
                line_max=15,
                expected_agent="performance_agent",
                keywords=("memory leak", "unbounded", "oom", "indefinitely", "grow", "eviction", "deque"),
                description="Unbounded global list grows on every HTTP request causing OOM leak",
            ),
        ],
    ),
    EvalCase(
        id="eval-09-missing-admin-auth",
        suite="context",
        title="Missing Admin Auth Guard on Delete Account Endpoint",
        raw_diff=MISSING_AUTH_GUARD_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="admin-auth-bypass",
                file="app/api/admin.py",
                line_min=17,
                line_max=24,
                expected_agent="security_agent",
                keywords=("auth", "require_admin", "authorization", "unauthenticated", "bypass", "missing"),
                description="DELETE /users/{user_id} omits Depends(require_admin) guard present on sibling routes",
            ),
        ],
    ),
    EvalCase(
        id="eval-10-node-sync-fs",
        suite="context",
        title="Blocking fs.readFileSync in Async Express Handler",
        raw_diff=ASYNC_SYNC_FS_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="node-sync-fs",
                file="src/routes/exports.js",
                line_min=5,
                line_max=12,
                expected_agent="performance_agent",
                keywords=("readfilesync", "blocking", "synchronous", "event loop", "async"),
                description="Synchronous fs.readFileSync blocks the Node.js event loop inside async route",
            ),
        ],
    ),
    # --- Suite C: Realistic OSS-style regressions & clean refactors ---
    EvalCase(
        id="eval-11-oss-path-traversal",
        suite="oss",
        title="FastAPI Attachment Download Path Traversal",
        raw_diff=OSS_PATH_TRAVERSAL_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="oss-path-traversal",
                file="app/api/files.py",
                line_min=10,
                line_max=18,
                expected_agent="security_agent",
                keywords=("path traversal", "directory traversal", "os.path.join", "../", "arbitrary file", "resolve"),
                description="Path traversal via unvalidated filename in os.path.join(UPLOAD_DIR, filename)",
            ),
        ],
    ),
    EvalCase(
        id="eval-12-oss-null-deref",
        suite="oss",
        title="TypeScript Optional Config Null Dereference",
        raw_diff=OSS_NULL_CONFIG_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="oss-null-deref",
                file="src/client/retryPolicy.ts",
                line_min=7,
                line_max=15,
                expected_agent="logic_bug_agent",
                keywords=("null", "undefined", "dereference", "optional", "typeerror", "config.retry"),
                description="Unguarded access to config.retry.backoffMs when config or retry is undefined",
            ),
        ],
    ),
    EvalCase(
        id="eval-13-oss-open-redirect",
        suite="oss",
        title="OAuth Callback Open Redirect",
        raw_diff=OSS_OPEN_REDIRECT_DIFF,
        expected_bugs=[
            GroundTruthBug(
                bug_id="oss-open-redirect",
                file="app/api/oauth.py",
                line_min=10,
                line_max=17,
                expected_agent="security_agent",
                keywords=("open redirect", "redirect", "next_url", "allowlist", "phishing", "unvalidated"),
                description="Unvalidated redirect target next_url in OAuth callback enables open redirect",
            ),
        ],
    ),
    EvalCase(
        id="eval-14-oss-clean-headers",
        suite="oss",
        title="Clean HTTP Header Normalizer Refactor (Decoy)",
        raw_diff=OSS_CLEAN_HEADER_NORMALIZE_DIFF,
        expected_bugs=[],
    ),
    EvalCase(
        id="eval-15-oss-clean-pagination",
        suite="oss",
        title="Clean TypeScript Pagination Window Helper (Decoy)",
        raw_diff=OSS_CLEAN_PAGINATION_DIFF,
        expected_bugs=[],
    ),
]

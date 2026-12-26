"""Five ground-truth sample PR diffs (bugs + clean decoys) for evaluating the Adversarial Critic."""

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
    title: str
    raw_diff: str
    expected_bugs: list[GroundTruthBug] = field(default_factory=list)


EVAL_CASES: list[EvalCase] = [
    EvalCase(
        id="eval-1-express-checkout",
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
        id="eval-2-fastapi-auth",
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
        id="eval-3-clean-refactor",
        title="Clean Order Formatter Refactor (Decoy)",
        raw_diff=CLEAN_REFACTOR_DIFF,
        expected_bugs=[],
    ),
    EvalCase(
        id="eval-4-python-webhook",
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
                description="SSRF via unvalidated user-supplied callback_url in httpx.AsyncClient.post",
            ),
        ],
    ),
    EvalCase(
        id="eval-5-clean-lru-cache",
        title="Clean Bounded Thread-Safe LRU Cache (Decoy)",
        raw_diff=CLEAN_LRU_CACHE_DIFF,
        expected_bugs=[],
    ),
]

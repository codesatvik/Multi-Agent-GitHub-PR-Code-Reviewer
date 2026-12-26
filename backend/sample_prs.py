"""Built-in production-authentic Sample PRs for one-click demos and smoke tests."""

from __future__ import annotations

from schemas import SamplePR

EXPRESS_MONGO_CHECKOUT_DIFF = """diff --git a/src/routes/checkout.js b/src/routes/checkout.js
index 4a19d2b..8c31e9f 100644
--- a/src/routes/checkout.js
+++ b/src/routes/checkout.js
@@ -12,8 +12,47 @@ const router = express.Router();
 router.post('/checkout', async (req, res) => {
   const db = req.app.locals.db;
   const { items, couponCode } = req.body;
-  if (!Array.isArray(items) || items.length === 0) {
+  if (!Array.isArray(items) || items.length === 0) {
     return res.status(400).json({ error: 'Cart is empty' });
   }
 
+  // Apply promotional coupon if provided
+  let discountRate = 0;
+  if (couponCode) {
+    const coupon = await db.collection('coupons').findOne({
+      code: couponCode,
+      active: true,
+    });
+    if (coupon) {
+      discountRate = coupon.discountRate;
+    }
+  }
+
+  let subtotal = 0;
+  for (const item of items) {
+    const product = await db.collection('products').findOne({ _id: item.productId });
+    const pricingRule = await db.collection('pricingRules').findOne({ category: product?.category });
+    if (!product) {
+      return res.status(404).json({ error: `Product ${item.productId} not found` });
+    }
+    if (product.stock < item.quantity) {
+      return res.status(409).json({ error: `Insufficient stock for ${product.name}` });
+    }
+
+    await db.collection('products').updateOne(
+      { _id: product._id },
+      { $inc: { stock: -item.quantity } }
+    );
+
+    const unitPrice = pricingRule ? product.price * (1 - pricingRule.markdown) : product.price;
+    subtotal += unitPrice * item.quantity;
+  }
+
+  const finalTotal = roundCurrency(subtotal * (1 - discountRate));
+  return res.status(200).json({ status: 'confirmed', total: finalTotal });
 });
+
+function roundCurrency(amount) {
+  return Math.round((amount + Number.EPSILON) * 100) / 100;
+}
"""

FASTAPI_AUTH_ROUTE_DIFF = """diff --git a/app/api/auth.py b/app/api/auth.py
index 91b2c0a..3f8d71c 100644
--- a/app/api/auth.py
+++ b/app/api/auth.py
@@ -1,14 +1,52 @@
+import hashlib
+import hmac
+import time
 from datetime import datetime, timedelta, timezone
 
+import jwt
+import requests
 from fastapi import APIRouter, Depends, HTTPException, status
 from pydantic import BaseModel, EmailStr
+from sqlalchemy import text
 from sqlalchemy.ext.asyncio import AsyncSession
 
 from app.db import get_session
 
 router = APIRouter(prefix="/auth", tags=["auth"])
+JWT_SECRET = "prod-hs256-super-secret-signing-key-94821"
+JWT_ALGORITHM = "HS256"
 
 
 class LoginRequest(BaseModel):
     email: EmailStr
     password: str
+
+
+def _verify_password_hash(plain: str, expected_hex: str) -> bool:
+    computed = hashlib.sha256(plain.encode("utf-8")).hexdigest()
+    return hmac.compare_digest(computed, expected_hex)
+
+
+@router.post("/login")
+async def login(payload: LoginRequest, session: AsyncSession = Depends(get_session)):
+    result = await session.execute(
+        text("SELECT id, email, password_hash FROM users WHERE email = :email"),
+        {"email": payload.email},
+    )
+    user = result.mappings().first()
+    if not user or not _verify_password_hash(payload.password, user["password_hash"]):
+        time.sleep(0.25)
+        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
+
+    requests.post(
+        "https://audit.internal/v1/login-events",
+        json={"user_id": user["id"], "email": user["email"]},
+        timeout=10,
+    )
+
+    expires = datetime.now(timezone.utc) + timedelta(hours=12)
+    token = jwt.encode(
+        {"sub": str(user["id"]), "exp": expires},
+        JWT_SECRET,
+        algorithm=JWT_ALGORITHM,
+    )
+    return {"access_token": token, "token_type": "bearer"}
"""

CLEAN_REFACTOR_DIFF = """diff --git a/src/utils/orderSummary.ts b/src/utils/orderSummary.ts
index 2e7a114..6b9c430 100644
--- a/src/utils/orderSummary.ts
+++ b/src/utils/orderSummary.ts
@@ -1,14 +1,42 @@
-export interface LineItem {
-  name: string;
-  price: number;
-  qty: number;
-}
+export interface LineItem {
+  readonly id: string;
+  readonly name: string;
+  readonly unitPriceCents: number;
+  readonly quantity: number;
+}
 
-export function getTotal(items: LineItem[]): number {
-  let t = 0;
-  for (let i = 0; i < items.length; i++) {
-    t += items[i].price * items[i].qty;
+export interface OrderSummary {
+  readonly itemCount: number;
+  readonly subtotalCents: number;
+  readonly discountCents: number;
+  readonly totalCents: number;
+  readonly formattedTotal: string;
+}
+
+export function calculateOrderSummary(
+  items: readonly LineItem[] | null | undefined,
+  discountPercent = 0,
+  currency = "USD"
+): OrderSummary {
+  const safeItems = Array.isArray(items) ? items : [];
+  const clampedDiscount = Number.isFinite(discountPercent)
+    ? Math.min(100, Math.max(0, discountPercent))
+    : 0;
+
+  const { itemCount, subtotalCents } = safeItems.reduce(
+    (acc, item) => {
+      const qty = Number.isInteger(item.quantity) && item.quantity > 0 ? item.quantity : 0;
+      const price = Number.isFinite(item.unitPriceCents) && item.unitPriceCents >= 0
+        ? Math.round(item.unitPriceCents)
+        : 0;
+      return {
+        itemCount: acc.itemCount + qty,
+        subtotalCents: acc.subtotalCents + price * qty,
+      };
+    },
+    { itemCount: 0, subtotalCents: 0 }
+  );
+
+  const discountCents = Math.round(subtotalCents * (clampedDiscount / 100));
+  const totalCents = Math.max(0, subtotalCents - discountCents);
+  const formattedTotal = new Intl.NumberFormat("en-US", {
+    style: "currency",
+    currency,
+  }).format(totalCents / 100);
+
+  return { itemCount, subtotalCents, discountCents, totalCents, formattedTotal };
 }
"""

SAMPLE_PRS: list[SamplePR] = [
    SamplePR(
        id="express-mongo-checkout",
        pr_number=142,
        branch_name="feat/checkout-coupons",
        base_branch="main",
        commit_sha="a9f3c21",
        title="Express/MongoDB Checkout Service",
        subtitle="Planted NoSQL injection, TOCTOU stock race condition, and N+1 query loop",
        category_tags=["Security", "Race Condition", "N+1 Query"],
        expected_highlights="Tests all 3 specialist agents firing in parallel and verified by the Adversarial Critic.",
        diff_preview_files=["src/routes/checkout.js"],
        raw_diff=EXPRESS_MONGO_CHECKOUT_DIFF,
    ),
    SamplePR(
        id="fastapi-auth-route",
        pr_number=147,
        branch_name="feat/auth-audit-login",
        base_branch="main",
        commit_sha="e4c81b0",
        title="FastAPI Auth & Session Endpoint",
        subtitle="Planted hardcoded JWT signing secret and blocking sync I/O inside an async route",
        category_tags=["Hardcoded Secret", "Blocking Sync I/O", "Safe SQL Decoy"],
        expected_highlights="Includes parameterized SQL & constant-time compare decoys to test Critic precision.",
        diff_preview_files=["app/api/auth.py"],
        raw_diff=FASTAPI_AUTH_ROUTE_DIFF,
    ),
    SamplePR(
        id="clean-refactor-pr",
        pr_number=151,
        branch_name="refactor/order-summary",
        base_branch="main",
        commit_sha="7d2f904",
        title="Clean Order Formatter Refactor",
        subtitle="Zero real bugs — idiomatic TypeScript refactor with null & bounds guards",
        category_tags=["Zero Bugs", "Critic Noise Filter", "Approve"],
        expected_highlights="Demonstrates the Adversarial Critic blocking false-positive nitpicks and approving clean PRs.",
        diff_preview_files=["src/utils/orderSummary.ts"],
        raw_diff=CLEAN_REFACTOR_DIFF,
    ),
]

_SAMPLE_MAP: dict[str, SamplePR] = {pr.id: pr for pr in SAMPLE_PRS}


def get_sample_prs() -> list[SamplePR]:
    return list(SAMPLE_PRS)


def get_sample_pr_by_id(sample_id: str) -> SamplePR | None:
    return _SAMPLE_MAP.get(sample_id)

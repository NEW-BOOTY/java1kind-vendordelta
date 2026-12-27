# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Stripe test-mode billing (Module J).

- Webhook signatures verified with HMAC-SHA256 against the RAW request body
  (Stripe `t=...,v1=...` scheme), with a 5-minute replay tolerance.
- Events are idempotent: billing_events.provider_event_id is the PK;
  duplicates and replays are acknowledged without re-processing.
- Entitlements derive ONLY from verified webhook events / stored subscription
  state — never from a browser success redirect.
- Live mode is hard-refused: any payload with livemode=true is rejected, and
  checkout payloads are built for test mode only (no network call is made by
  this module; the server creates Checkout sessions via the Stripe API only
  when a test-mode key is configured, otherwise it returns a labeled stub).
"""
import hashlib
import hmac
import json
import time

from .store import PLAN_LIMITS

REPLAY_TOLERANCE_SECONDS = 300
PRICE_ENV = {"starter": "STRIPE_PRICE_STARTER", "team": "STRIPE_PRICE_TEAM"}


def verify_signature(raw_body, signature_header, secret, now=None):
    """Return (ok, reason). Mirrors Stripe's documented verification scheme."""
    if not signature_header or not secret:
        return False, "missing_signature_or_secret"
    parts = {}
    signatures = []
    for item in signature_header.split(","):
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        if key.strip() == "t":
            parts["t"] = value.strip()
        elif key.strip() == "v1":
            signatures.append(value.strip())
    if "t" not in parts or not signatures:
        return False, "malformed_signature_header"
    timestamp = int(parts["t"])
    now = int(time.time()) if now is None else now
    if abs(now - timestamp) > REPLAY_TOLERANCE_SECONDS:
        return False, "timestamp_outside_tolerance"
    signed_payload = f"{timestamp}.".encode() + raw_body
    expected = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    if any(hmac.compare_digest(expected, sig) for sig in signatures):
        return True, "ok"
    return False, "signature_mismatch"


def sign_payload(raw_body, secret, timestamp):
    """Test helper: produce a Stripe-style signature header for fixtures."""
    signed = f"{timestamp}.".encode() + raw_body
    sig = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={sig}"


def plan_for_price(price_id, price_map):
    for plan, pid in price_map.items():
        if pid and pid == price_id:
            return plan
    return None


def process_event(store, event, price_map, at):
    """Apply a verified event. Returns status string. Idempotent."""
    if event.get("livemode") is True:
        return "rejected_live_mode"
    event_id = event.get("id")
    if not event_id:
        return "rejected_missing_id"
    existing = store.query_one("SELECT provider_event_id FROM billing_events WHERE provider_event_id=?", (event_id,))
    if existing:
        return "duplicate"
    store.execute(
        "INSERT INTO billing_events (provider_event_id,type,payload,processed_at) VALUES (?,?,?,?)",
        (event_id, event.get("type", ""), json.dumps(event)[:20000], at))
    etype = event.get("type", "")
    obj = (event.get("data") or {}).get("object") or {}
    if etype in ("checkout.session.completed", "customer.subscription.created",
                 "customer.subscription.updated", "customer.subscription.deleted",
                 "invoice.payment_failed", "invoice.paid"):
        customer_id = obj.get("customer")
        org = store.query_one("SELECT * FROM orgs WHERE stripe_customer_id=?", (customer_id,)) if customer_id else None
        if etype == "checkout.session.completed" and obj.get("client_reference_id"):
            org = store.query_one("SELECT * FROM orgs WHERE id=?", (int(obj["client_reference_id"]),))
            if org and customer_id:
                store.execute("UPDATE orgs SET stripe_customer_id=? WHERE id=?", (customer_id, org["id"]))
        if org:
            _apply_subscription_state(store, org, etype, obj, price_map, at)
    return "processed"


def _apply_subscription_state(store, org, etype, obj, price_map, at):
    org_id = org["id"]
    status = obj.get("status")
    if etype == "invoice.payment_failed":
        status = "past_due"
    if etype == "customer.subscription.deleted":
        status = "canceled"
    plan = org["plan"]
    items = ((obj.get("items") or {}).get("data") or [])
    if items:
        price_id = ((items[0].get("price") or {}).get("id"))
        mapped = plan_for_price(price_id, price_map)
        if mapped:
            plan = mapped
    if status in ("canceled", "unpaid", "incomplete_expired"):
        plan = "free"
    store.execute(
        "INSERT INTO subscriptions (org_id,stripe_subscription_id,plan,status,current_period_end,updated_at)"
        " VALUES (?,?,?,?,?,?) ON CONFLICT(org_id) DO UPDATE SET stripe_subscription_id=excluded.stripe_subscription_id,"
        " plan=excluded.plan, status=excluded.status, current_period_end=excluded.current_period_end,"
        " updated_at=excluded.updated_at",
        (org_id, obj.get("id"), plan, status or "unknown", obj.get("current_period_end"), at))
    store.execute("UPDATE orgs SET plan=?, subscription_status=? WHERE id=?",
                  (plan, status or "unknown", org_id))
    store.audit("stripe_webhook", f"subscription_{status}", f"org_id={org_id} plan={plan}", at)


def entitlement_limit(store, org_id):
    org = store.query_one("SELECT plan FROM orgs WHERE id=?", (org_id,))
    return PLAN_LIMITS.get((org or {}).get("plan", "free"), 1)


def build_checkout_payload(org_id, plan, price_map, success_url, cancel_url):
    """Payload for a test-mode Checkout session. Labeled; makes no network call."""
    if plan not in price_map or not price_map.get(plan):
        return {"ok": False, "error": "price_not_configured_for_plan", "mode": "test"}
    return {
        "ok": True, "mode": "test",
        "payload": {
            "mode": "subscription",
            "client_reference_id": str(org_id),
            "line_items": [{"price": price_map[plan], "quantity": 1}],
            "success_url": success_url, "cancel_url": cancel_url,
        },
    }
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

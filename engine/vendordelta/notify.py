# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Notification engine (Module G) — console adapter only in Phases 1–4.

Nothing is sent externally. The console adapter records the message as
'delivered_console' so delivery state is honest: queued != delivered, and
console delivery is labeled as such everywhere it appears.
Dedupe is enforced by a UNIQUE dedupe_key; retries are bounded; failures are
logged with their error.
"""
import json

MAX_ATTEMPTS = 3


def queue_notification(store, org_id, kind, dedupe_key, payload, at):
    prefs = store.query_one("SELECT * FROM notification_prefs WHERE org_id=?", (org_id,)) or {}
    if prefs.get("unsubscribed"):
        return {"queued": False, "reason": "unsubscribed"}
    if kind == "material_change" and not prefs.get("email_alerts", 1):
        return {"queued": False, "reason": "alerts_disabled"}
    if kind == "weekly_digest" and not prefs.get("weekly_digest", 1):
        return {"queued": False, "reason": "digest_disabled"}
    existing = store.query_one("SELECT id FROM notifications WHERE dedupe_key=?", (dedupe_key,))
    if existing:
        return {"queued": False, "reason": "duplicate"}
    store.execute(
        "INSERT INTO notifications (org_id,kind,dedupe_key,payload,status,created_at) VALUES (?,?,?,?, 'queued', ?)",
        (org_id, kind, dedupe_key, json.dumps(payload), at))
    return {"queued": True}


def deliver_pending(store, at, console_log=None):
    """Deliver queued notifications via the console adapter. Returns counts."""
    rows = store.query("SELECT * FROM notifications WHERE status IN ('queued','failed') AND attempts<? ORDER BY id",
                       (MAX_ATTEMPTS,))
    delivered, failed = 0, 0
    for row in rows:
        try:
            message = json.loads(row["payload"])
            if console_log is not None:
                console_log.append({"org_id": row["org_id"], "kind": row["kind"], "message": message})
            store.execute(
                "UPDATE notifications SET status='delivered_console', attempts=attempts+1, delivered_at=? WHERE id=?",
                (at, row["id"]))
            delivered += 1
        except Exception as exc:  # adapter failure path — recorded, retried later
            store.execute(
                "UPDATE notifications SET status='failed', attempts=attempts+1, last_error=? WHERE id=?",
                (str(exc)[:300], row["id"]))
            failed += 1
    return {"delivered_console": delivered, "failed": failed}
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

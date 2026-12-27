# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Phase 5 operations: metrics, ops alerts, retry queue with exponential
backoff, and dead-letter handling.

Retry policy: a failed fetch is queued with next_attempt = now + 2^attempts
minutes (capped at 6h). After max_attempts (default 5) the entry moves to
dead_letters and an ops alert is recorded. Nothing fails silently.
"""
from datetime import datetime, timedelta, timezone

from .auth import now_iso

MAX_BACKOFF_MINUTES = 360


def _parse(ts):
    return datetime.fromisoformat(ts)


def _plus_minutes(ts, minutes):
    return (_parse(ts) + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def record_metric(store, name, value, at=None):
    store.execute("INSERT INTO metrics (name,value,at) VALUES (?,?,?)",
                  (name, float(value), at or now_iso()))


def latest_metrics(store, limit=50):
    return store.query(
        "SELECT name, value, at FROM metrics WHERE id IN"
        " (SELECT MAX(id) FROM metrics GROUP BY name) ORDER BY name")


def record_alert(store, kind, detail, at=None):
    store.execute("INSERT INTO ops_alerts (kind,detail,at) VALUES (?,?,?)",
                  (kind, detail, at or now_iso()))


def enqueue_retry(store, kind, ref_id, at, error, max_attempts=5):
    """Queue a retry. Returns True when newly queued (False if already queued)."""
    existing = store.query_one("SELECT id FROM retry_queue WHERE kind=? AND ref_id=?", (kind, ref_id))
    if existing:
        return False
    store.execute(
        "INSERT INTO retry_queue (kind,ref_id,attempts,max_attempts,next_attempt_at,last_error,created_at)"
        " VALUES (?,?,0,?,?,?,?)",
        (kind, ref_id, max_attempts, _plus_minutes(at, 2), str(error)[:300], at))
    return True


def process_retries(store, evidence_dir, at=None, transport=None, sleeper=lambda s: None):
    """Execute due retries. Returns counts. Success removes the queue entry;
    failure re-queues with backoff or dead-letters after max_attempts."""
    from .monitor import process_document  # deferred: avoids an import cycle

    at = at or now_iso()
    due = store.query("SELECT * FROM retry_queue WHERE next_attempt_at<=? ORDER BY id", (at,))
    result = {"due": len(due), "succeeded": 0, "rescheduled": 0, "dead_lettered": 0}
    for row in due:
        attempts = row["attempts"] + 1
        succeeded = False
        error = None
        if row["kind"] == "fetch":
            doc = store.get_document(row["ref_id"])
            if doc is None:
                succeeded = True  # document removed; nothing left to retry
            else:
                outcome = process_document(store, doc, evidence_dir, transport=transport,
                                           at=at, sleeper=sleeper)
                succeeded = outcome["outcome"] in ("ok", "not_modified", "robots_disallowed")
                error = outcome.get("error")
        else:
            error = f"unknown_retry_kind:{row['kind']}"
        if succeeded:
            store.execute("DELETE FROM retry_queue WHERE id=?", (row["id"],))
            result["succeeded"] += 1
        elif attempts >= row["max_attempts"]:
            store.execute("DELETE FROM retry_queue WHERE id=?", (row["id"],))
            store.execute(
                "INSERT INTO dead_letters (kind,ref_id,last_error,attempts,moved_at) VALUES (?,?,?,?,?)",
                (row["kind"], row["ref_id"], str(error)[:300], attempts, at))
            record_alert(store, "dead_letter",
                         f"{row['kind']}:{row['ref_id']} exhausted {attempts} attempts: {error}", at)
            record_metric(store, "retries.dead_lettered", 1, at)
            result["dead_lettered"] += 1
        else:
            backoff = min(2 ** attempts, MAX_BACKOFF_MINUTES)
            store.execute(
                "UPDATE retry_queue SET attempts=?, next_attempt_at=?, last_error=? WHERE id=?",
                (attempts, _plus_minutes(at, backoff), str(error)[:300], row["id"]))
            result["rescheduled"] += 1
    record_metric(store, "retries.queue_depth",
                  store.query_one("SELECT COUNT(*) AS n FROM retry_queue")["n"], at)
    return result
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Phase 5 scheduler: persistent, overlap-safe, missed-run aware.

Jobs: monitor (hourly), retries (every 15 min), digest (weekly),
evidence (monthly), healthcheck (daily ops snapshot).
State lives in scheduler_state so restarts keep history. Overlap protection
is a single-row lock with a heartbeat; a lock whose heartbeat is older than
LOCK_STALE_SECONDS is treated as abandoned (crashed holder) and taken over,
with the takeover recorded as an ops alert. Missed schedules are detected
when a job runs more than 2 intervals late: missed_count increments, an ops
alert is recorded, and the job runs immediately (catch-up, never silently
dropped).
"""
import json
import socket
from datetime import datetime, timedelta

from .auth import now_iso
from .monitor import health, run_monitoring
from .notify import deliver_pending, queue_notification
from .ops import process_retries, record_alert, record_metric
from . import evidence

LOCK_STALE_SECONDS = 900

JOB_INTERVALS = {
    "monitor": 3600,
    "retries": 900,
    "digest": 7 * 24 * 3600,
    "evidence": 30 * 24 * 3600,
    "healthcheck": 24 * 3600,
}


def _parse(ts):
    return datetime.fromisoformat(ts)


def acquire_lock(store, at, holder=None):
    holder = holder or f"{socket.gethostname()}"
    row = store.query_one("SELECT * FROM scheduler_lock WHERE id=1")
    ts = _parse(at)
    if row and row["heartbeat_at"]:
        age = (ts - _parse(row["heartbeat_at"])).total_seconds()
        if age < LOCK_STALE_SECONDS and row["holder"] != holder:
            return False
        if age >= LOCK_STALE_SECONDS:
            record_alert(store, "scheduler_lock_takeover",
                         f"stale lock from {row['holder']} (heartbeat {age:.0f}s old)", at)
    store.execute(
        "INSERT INTO scheduler_lock (id,holder,heartbeat_at) VALUES (1,?,?)"
        " ON CONFLICT(id) DO UPDATE SET holder=excluded.holder, heartbeat_at=excluded.heartbeat_at",
        (holder, at))
    return True


def release_lock(store, holder=None):
    holder = holder or f"{socket.gethostname()}"
    store.execute("DELETE FROM scheduler_lock WHERE id=1 AND holder=?", (holder,))


def _job_monitor(store, evidence_dir, at, transport=None):
    result = run_monitoring(store, evidence_dir, at=at, transport=transport)
    deliver_pending(store, at)
    return result


def _job_retries(store, evidence_dir, at, transport=None):
    return process_retries(store, evidence_dir, at=at, transport=transport)


def _job_digest(store, evidence_dir, at, transport=None):
    queued = 0
    for org in store.query("SELECT id FROM orgs"):
        r = queue_notification(store, org["id"], "weekly_digest",
                               f"digest:{org['id']}:{at[:10]}",
                               {"kind": "weekly_digest"}, at)
        queued += 1 if r.get("queued") else 0
    delivered = deliver_pending(store, at)
    return {"digests_queued": queued, **delivered}


def _job_evidence(store, evidence_dir, at, transport=None):
    generated = 0
    for org in store.query("SELECT id FROM orgs"):
        pkg = evidence.build_package(store, org["id"], "0000-01-01", at, at)
        record_metric(store, f"evidence.packages.org_{org['id']}", 1, at)
        generated += 1 if pkg else 0
    return {"evidence_packages_generated": generated}


def _job_healthcheck(store, evidence_dir, at, transport=None):
    h = health(store)
    record_metric(store, "health.coverage_ok_pct", h["coverage_ok_pct"], at)
    record_metric(store, "health.documents_failed", h["documents_failed"], at)
    if h["documents_failed"]:
        record_alert(store, "health_documents_failed",
                     f"{h['documents_failed']} document(s) in failed state", at)
    return h


JOBS = {
    "monitor": _job_monitor,
    "retries": _job_retries,
    "digest": _job_digest,
    "evidence": _job_evidence,
    "healthcheck": _job_healthcheck,
}


def tick(store, evidence_dir, at=None, jobs=None, holder=None, transport=None):
    """Run every due job once. Returns per-job outcomes. Safe to call often:
    jobs that are not due are skipped, and the lock prevents overlap."""
    at = at or now_iso()
    if not acquire_lock(store, at, holder=holder):
        return {"locked": True, "ran": {}}
    ran = {}
    try:
        for name in (jobs or list(JOBS)):
            interval = JOB_INTERVALS[name]
            state = store.query_one("SELECT * FROM scheduler_state WHERE job_name=?", (name,))
            due = True
            missed = 0
            if state and state["last_run_at"]:
                elapsed = (_parse(at) - _parse(state["last_run_at"])).total_seconds()
                due = elapsed >= interval
                if elapsed >= 2 * interval:
                    missed = int(elapsed // interval) - 1
            if not due:
                ran[name] = {"skipped": "not_due"}
                continue
            if missed:
                current = (state["missed_count"] if state else 0) + missed
                record_alert(store, "schedule_missed",
                             f"job {name} missed {missed} run(s)", at)
            else:
                current = state["missed_count"] if state else 0
            try:
                stats = JOBS[name](store, evidence_dir, at, transport=transport)
                status = "completed"
            except Exception as exc:  # a failing job must not kill the scheduler
                stats = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
                status = "failed"
                record_alert(store, "job_failed", f"{name}: {stats['error']}", at)
            store.execute(
                "INSERT INTO scheduler_state (job_name,last_run_at,last_status,last_stats,missed_count,updated_at)"
                " VALUES (?,?,?,?,?,?) ON CONFLICT(job_name) DO UPDATE SET last_run_at=excluded.last_run_at,"
                " last_status=excluded.last_status, last_stats=excluded.last_stats,"
                " missed_count=excluded.missed_count, updated_at=excluded.updated_at",
                (name, at, status, json.dumps(stats)[:2000], current, at))
            ran[name] = {"status": status, "missed_before_run": missed, "stats": stats}
            store.execute("UPDATE scheduler_lock SET heartbeat_at=? WHERE id=1", (at,))
    finally:
        release_lock(store, holder=holder)
    return {"locked": False, "ran": ran}


def scheduler_status(store):
    rows = store.query("SELECT * FROM scheduler_state ORDER BY job_name")
    return {"jobs": rows,
            "alerts": store.query("SELECT * FROM ops_alerts WHERE acknowledged=0 ORDER BY id DESC LIMIT 20")}
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

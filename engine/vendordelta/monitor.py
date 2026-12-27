# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Monitoring pipeline (Modules B–E + daily operations, Section 4).

Pipeline per document: validate -> robots -> fetch (conditional) ->
normalize -> SHA-256 -> compare -> classify -> snapshot + Git evidence ->
evidence record -> watchlist match -> notification queue.
Job execution is idempotent per (kind, period-key) via the jobs table, and a
job row left 'running' by a crash is marked 'interrupted' on the next run.
Fetch failures are handed to the Phase 5 retry queue (ops.py); exhausted
retries land in the dead-letter table with an ops alert.
"""
import json
import subprocess
from pathlib import Path

from . import PROCESSING_VERSION
from .auth import now_iso
from .classify import classify_change
from .fetcher import check_robots, fetch
from .normalize import normalize_document
from .notify import queue_notification


def _git_snapshot(evidence_dir, vendor_id, document_id, content_hash, text, meta):
    """Store a snapshot in a dedicated evidence Git repo. Returns commit or None."""
    repo = Path(evidence_dir)
    repo.mkdir(parents=True, exist_ok=True)
    target_dir = repo / vendor_id
    target_dir.mkdir(parents=True, exist_ok=True)
    snapshot_file = target_dir / f"{document_id}-{content_hash[:12]}.txt"
    if not snapshot_file.exists():
        snapshot_file.write_text(text, encoding="utf-8")
    manifest_file = target_dir / "manifest.jsonl"
    with manifest_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(meta, sort_keys=True) + "\n")
    try:
        if not (repo / ".git").exists():
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True,
                           capture_output=True, timeout=30)
            subprocess.run(["git", "config", "user.name", "VendorDelta Evidence"], cwd=repo,
                           check=True, capture_output=True, timeout=10)
            subprocess.run(["git", "config", "user.email", "evidence@java1kind.xyz"], cwd=repo,
                           check=True, capture_output=True, timeout=10)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True, timeout=30)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=repo,
                                capture_output=True, text=True, timeout=30)
        if status.stdout.strip():
            subprocess.run(["git", "commit", "-q", "-m",
                            f"snapshot {vendor_id}/{document_id} {content_hash[:12]}"],
                           cwd=repo, check=True, capture_output=True, timeout=30)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo,
                              capture_output=True, text=True, timeout=30)
        return head.stdout.strip() or None
    except Exception:
        return None  # Git is tamper-evident history, not the system of record.


def process_document(store, doc, evidence_dir, transport=None, at=None,
                     sleeper=lambda s: None, allow_http=False, check_robots_first=True):
    """Process one document. Returns an outcome dict. Used by the scheduled
    monitoring run and by the retry queue with identical semantics."""
    at = at or now_iso()
    outcome = {"document_id": doc["id"], "outcome": "failed", "changed": 0,
               "material": 0, "notifications_queued": 0}
    if check_robots_first:
        robots = check_robots(doc["url"], transport=transport)
        store.execute("UPDATE vendors SET robots_status=? WHERE id=?", (robots, doc["vendor_id"]))
        if robots == "disallowed":
            outcome["outcome"] = "robots_disallowed"
            store.execute("UPDATE documents SET last_checked_at=?, last_status='robots_disallowed' WHERE id=?",
                          (at, doc["id"]))
            return outcome
    prev = store.latest_snapshot(doc["id"])
    result = fetch(doc["url"], etag=doc.get("etag"), last_modified=doc.get("last_modified"),
                   transport=transport, sleeper=sleeper, allow_http=allow_http)
    if result.status == "not_modified":
        outcome["outcome"] = "not_modified"
        store.execute("UPDATE documents SET last_checked_at=?, last_status='not_modified' WHERE id=?",
                      (at, doc["id"]))
        return outcome
    if result.status == "failed":
        store.execute("UPDATE documents SET last_checked_at=?, last_status=? WHERE id=?",
                      (at, f"fetch_failed:{result.error}", doc["id"]))
        store.execute(
            "INSERT INTO evidence (vendor_id,document_id,source_url,retrieved_at,previous_hash,current_hash,"
            "classification,processing_version) VALUES (?,?,?,?,?,?, 'FETCH_FAILED', ?)",
            (doc["vendor_id"], doc["id"], doc["url"], at,
             prev["content_hash"] if prev else None, prev["content_hash"] if prev else "none",
             PROCESSING_VERSION))
        outcome["error"] = result.error
        return outcome
    outcome["outcome"] = "ok"
    normalized, content_hash, _nv = normalize_document(result.body, result.content_type)
    previous_hash = prev["content_hash"] if prev else None
    if prev and previous_hash == content_hash:
        store.execute("UPDATE documents SET last_checked_at=?, last_status='ok_no_change', etag=?, last_modified=? WHERE id=?",
                      (at, result.etag, result.last_modified, doc["id"]))
        return outcome
    old_text = ""
    if prev and prev.get("normalized_path"):
        p = Path(prev["normalized_path"])
        if p.exists():
            old_text = p.read_text(encoding="utf-8")
    classification = classify_change(old_text, normalized) if prev else {
        "classification": "REVIEW_REQUIRED", "signals": ["initial_snapshot"], "added": [], "removed": []}
    meta = {"vendor_id": doc["vendor_id"], "document_id": doc["id"], "source_url": doc["url"],
            "retrieved_at": at, "previous_hash": previous_hash, "current_hash": content_hash,
            "classification": classification["classification"]}
    commit = _git_snapshot(evidence_dir, doc["vendor_id"], doc["id"], content_hash, normalized, meta)
    snap_dir = Path(evidence_dir) / "normalized"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_path = snap_dir / f"{doc['id']}-{content_hash[:12]}.txt"
    if not snap_path.exists():
        snap_path.write_text(normalized, encoding="utf-8")
    cur_snap = store.execute(
        "INSERT INTO snapshots (document_id,content_hash,previous_hash,normalized_path,retrieved_at,"
        "fetch_status,http_status,git_commit) VALUES (?,?,?,?,?,?,?,?)",
        (doc["id"], content_hash, previous_hash, str(snap_path), at, "ok", result.http_status, commit))
    cur_ev = store.execute(
        "INSERT INTO evidence (vendor_id,document_id,source_url,retrieved_at,previous_hash,current_hash,"
        "snapshot_id,git_commit,classification,diff_ref,processing_version) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (doc["vendor_id"], doc["id"], doc["url"], at, previous_hash, content_hash,
         cur_snap.lastrowid, commit, classification["classification"],
         f"snapshot:{cur_snap.lastrowid}", PROCESSING_VERSION))
    cls = classification["classification"]
    if prev is None:
        # Initial snapshot establishes the baseline; it is evidence,
        # not a change, and must never alert customers.
        cls = "NO_CHANGE"
    if cls not in ("NO_CHANGE", "COSMETIC_CHANGE"):
        outcome["changed"] = 1
        cur_ch = store.execute(
            "INSERT INTO changes (document_id,vendor_id,classification,signals,added,removed,detected_at,evidence_id)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (doc["id"], doc["vendor_id"], cls, json.dumps(classification["signals"]),
             json.dumps(classification["added"][:50]), json.dumps(classification["removed"][:50]),
             at, cur_ev.lastrowid))
        if cls == "MATERIAL_CHANGE":
            outcome["material"] = 1
            for org_id in store.orgs_watching(doc["vendor_id"]):
                queued = queue_notification(
                    store, org_id, "material_change", f"material:{cur_ch.lastrowid}:{org_id}",
                    {"change_id": cur_ch.lastrowid, "vendor_id": doc["vendor_id"],
                     "classification": cls, "source_url": doc["url"],
                     "current_hash": content_hash, "previous_hash": previous_hash}, at)
                if queued.get("queued"):
                    outcome["notifications_queued"] += 1
    store.execute("UPDATE documents SET last_checked_at=?, last_status='ok', etag=?, last_modified=? WHERE id=?",
                  (at, result.etag, result.last_modified, doc["id"]))
    return outcome


def run_monitoring(store, evidence_dir, transport=None, at=None, sleeper=lambda s: None,
                   allow_http=False, check_robots_first=True):
    at = at or now_iso()
    job_key = f"monitor:{at[:13]}"  # hourly idempotency bucket
    existing = store.query_one("SELECT * FROM jobs WHERE idempotency_key=?", (job_key,))
    if existing and existing["status"] == "completed":
        return {"skipped": True, "reason": "job_already_completed", "job_key": job_key}
    store.execute("UPDATE jobs SET status='interrupted' WHERE kind='monitor' AND status='running'")
    cur = store.execute(
        "INSERT OR REPLACE INTO jobs (kind,idempotency_key,status,started_at) VALUES ('monitor',?,'running',?)",
        (job_key, at))
    job_id = cur.lastrowid
    stats = {"checked": 0, "ok": 0, "not_modified": 0, "failed": 0, "changed": 0,
             "material": 0, "notifications_queued": 0, "robots_disallowed": 0, "retries_queued": 0}
    for doc in store.list_documents():
        stats["checked"] += 1
        outcome = process_document(store, doc, evidence_dir, transport=transport, at=at,
                                   sleeper=sleeper, allow_http=allow_http,
                                   check_robots_first=check_robots_first)
        if outcome["outcome"] == "ok":
            stats["ok"] += 1
        elif outcome["outcome"] == "not_modified":
            stats["not_modified"] += 1
        elif outcome["outcome"] == "robots_disallowed":
            stats["robots_disallowed"] += 1
            stats["failed"] += 1
        else:
            stats["failed"] += 1
            from .ops import enqueue_retry
            if enqueue_retry(store, "fetch", doc["id"], at, outcome.get("error", "fetch_failed")):
                stats["retries_queued"] += 1
        stats["changed"] += outcome["changed"]
        stats["material"] += outcome["material"]
        stats["notifications_queued"] += outcome["notifications_queued"]
    store.execute("UPDATE jobs SET status='completed', finished_at=?, stats=? WHERE id=?",
                  (at, json.dumps(stats), job_id))
    from .ops import record_metric
    total = max(stats["checked"], 1)
    record_metric(store, "monitor.coverage_ok_pct", round(100.0 * (stats["ok"] + stats["not_modified"]) / total, 2), at)
    record_metric(store, "monitor.failed", stats["failed"], at)
    record_metric(store, "monitor.material_changes", stats["material"], at)
    return {"skipped": False, "job_key": job_key, **stats}


def health(store):
    docs = store.list_documents()
    checked = [d for d in docs if d["last_status"]]
    ok = sum(1 for d in docs if (d["last_status"] or "").startswith("ok")
             or d["last_status"] == "not_modified")
    result = {
        "vendors": len(store.list_vendors()),
        "documents": len(docs),
        "documents_ok": ok,
        "documents_failed": sum(1 for d in docs if "failed" in (d["last_status"] or "")),
        "documents_never_checked": sum(1 for d in docs if not d["last_status"]),
        "coverage_ok_pct": round(100.0 * ok / max(len(docs), 1), 2),
        "snapshots": store.query_one("SELECT COUNT(*) AS n FROM snapshots")["n"],
        "changes_total": store.query_one("SELECT COUNT(*) AS n FROM changes")["n"],
    }
    try:
        result["retry_queue_depth"] = store.query_one("SELECT COUNT(*) AS n FROM retry_queue")["n"]
        result["dead_letters"] = store.query_one("SELECT COUNT(*) AS n FROM dead_letters")["n"]
        result["unacknowledged_alerts"] = store.query_one(
            "SELECT COUNT(*) AS n FROM ops_alerts WHERE acknowledged=0")["n"]
    except Exception:
        pass  # pre-Phase-5 database without ops tables
    return result
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

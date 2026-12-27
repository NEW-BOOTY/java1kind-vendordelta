# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""SQLite operational store (D1-portable SQL). Module E/F data layer.

Tenant rule: every customer-scoped query takes org_id and filters on it.
There is no code path that returns another tenant's watchlist, changes,
notifications, or reports.
"""
import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, website TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active', verification_status TEXT NOT NULL DEFAULT 'unverified',
  robots_status TEXT NOT NULL DEFAULT 'unknown', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY, vendor_id TEXT NOT NULL REFERENCES vendors(id),
  category TEXT NOT NULL, url TEXT NOT NULL, fetch_strategy TEXT NOT NULL DEFAULT 'http',
  frequency TEXT NOT NULL DEFAULT 'daily', last_checked_at TEXT, last_status TEXT,
  etag TEXT, last_modified TEXT, UNIQUE(vendor_id, category)
);
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT, document_id TEXT NOT NULL REFERENCES documents(id),
  content_hash TEXT NOT NULL, previous_hash TEXT, normalized_path TEXT,
  retrieved_at TEXT NOT NULL, fetch_status TEXT NOT NULL, http_status INTEGER,
  git_commit TEXT, UNIQUE(document_id, content_hash, retrieved_at)
);
CREATE TABLE IF NOT EXISTS evidence (
  id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id TEXT NOT NULL, document_id TEXT NOT NULL,
  source_url TEXT NOT NULL, retrieved_at TEXT NOT NULL, previous_hash TEXT, current_hash TEXT NOT NULL,
  snapshot_id INTEGER, git_commit TEXT, classification TEXT NOT NULL, diff_ref TEXT,
  processing_version TEXT NOT NULL, integrity_status TEXT NOT NULL DEFAULT 'sha256_recorded'
);
CREATE TABLE IF NOT EXISTS changes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, document_id TEXT NOT NULL, vendor_id TEXT NOT NULL,
  classification TEXT NOT NULL, signals TEXT NOT NULL DEFAULT '[]',
  added TEXT NOT NULL DEFAULT '[]', removed TEXT NOT NULL DEFAULT '[]',
  detected_at TEXT NOT NULL, evidence_id INTEGER
);
CREATE TABLE IF NOT EXISTS orgs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, plan TEXT NOT NULL DEFAULT 'free',
  stripe_customer_id TEXT, subscription_status TEXT NOT NULL DEFAULT 'none',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT, org_id INTEGER NOT NULL REFERENCES orgs(id),
  email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'owner',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  expires_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlist (
  org_id INTEGER NOT NULL REFERENCES orgs(id), vendor_id TEXT NOT NULL REFERENCES vendors(id),
  added_at TEXT NOT NULL, PRIMARY KEY (org_id, vendor_id)
);
CREATE TABLE IF NOT EXISTS notification_prefs (
  org_id INTEGER PRIMARY KEY REFERENCES orgs(id), email_alerts INTEGER NOT NULL DEFAULT 1,
  weekly_digest INTEGER NOT NULL DEFAULT 1, slack_webhook TEXT, unsubscribed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, org_id INTEGER NOT NULL, kind TEXT NOT NULL,
  dedupe_key TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at TEXT NOT NULL, delivered_at TEXT
);
CREATE TABLE IF NOT EXISTS billing_events (
  provider_event_id TEXT PRIMARY KEY, type TEXT NOT NULL, payload TEXT NOT NULL, processed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS subscriptions (
  org_id INTEGER PRIMARY KEY REFERENCES orgs(id), stripe_subscription_id TEXT, plan TEXT NOT NULL,
  status TEXT NOT NULL, current_period_end TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'running', started_at TEXT NOT NULL, finished_at TEXT, stats TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '', at TEXT NOT NULL
);
-- Phase 5 operations tables (added additively; existing databases migrate
-- automatically because every statement uses IF NOT EXISTS).
CREATE TABLE IF NOT EXISTS scheduler_state (
  job_name TEXT PRIMARY KEY, last_run_at TEXT, last_status TEXT,
  last_stats TEXT, missed_count INTEGER NOT NULL DEFAULT 0, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS scheduler_lock (
  id INTEGER PRIMARY KEY CHECK (id = 1), holder TEXT, heartbeat_at TEXT
);
CREATE TABLE IF NOT EXISTS retry_queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ref_id TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 5,
  next_attempt_at TEXT NOT NULL, last_error TEXT, created_at TEXT NOT NULL,
  UNIQUE(kind, ref_id)
);
CREATE TABLE IF NOT EXISTS dead_letters (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ref_id TEXT NOT NULL,
  payload TEXT NOT NULL DEFAULT '', last_error TEXT, attempts INTEGER NOT NULL,
  moved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, value REAL NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ops_alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0
);
"""

PLAN_LIMITS = {"free": 1, "starter": 25, "team": 100}
PLAN_PRICES_USD = {"starter": 19, "team": 49}


class Store:
    def __init__(self, db_path):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        # Additive migration (Phase 6): changes.review_status —
        # 'unreviewed' | 'verified' | 'false_positive'. Only 'verified'
        # changes may appear in public exports and weekly reports.
        cols = {row[1] for row in self.conn.execute("PRAGMA table_info(changes)").fetchall()}
        if "review_status" not in cols:
            self.conn.execute(
                "ALTER TABLE changes ADD COLUMN review_status TEXT NOT NULL DEFAULT 'unreviewed'")
        self.conn.commit()

    def execute(self, sql, params=()):
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def query(self, sql, params=()):
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def query_one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ---- registry ----
    def upsert_vendor(self, vendor):
        self.execute(
            "INSERT INTO vendors (id,name,website,status,verification_status,robots_status,created_at)"
            " VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,"
            " website=excluded.website, verification_status=excluded.verification_status,"
            " robots_status=excluded.robots_status",
            (vendor["id"], vendor["name"], vendor["website"], vendor.get("status", "active"),
             vendor.get("verification_status", "unverified"), vendor.get("robots_status", "unknown"),
             vendor["created_at"]),
        )
        for doc in vendor.get("documents", []):
            self.execute(
                "INSERT INTO documents (id,vendor_id,category,url,fetch_strategy,frequency)"
                " VALUES (?,?,?,?,?,?) ON CONFLICT(vendor_id,category) DO UPDATE SET url=excluded.url",
                (doc["id"], vendor["id"], doc["category"], doc["url"],
                 doc.get("fetch_strategy", "http"), doc.get("frequency", "daily")),
            )

    def list_vendors(self):
        return self.query("SELECT * FROM vendors ORDER BY name")

    def list_documents(self, due_only=False):
        return self.query("SELECT * FROM documents ORDER BY vendor_id, category")

    def get_document(self, document_id):
        return self.query_one("SELECT * FROM documents WHERE id=?", (document_id,))

    def latest_snapshot(self, document_id):
        return self.query_one(
            "SELECT * FROM snapshots WHERE document_id=? ORDER BY id DESC LIMIT 1", (document_id,))

    # ---- watchlist (tenant-scoped) ----
    def watchlist_add(self, org_id, vendor_id, added_at):
        plan = (self.query_one("SELECT plan FROM orgs WHERE id=?", (org_id,)) or {}).get("plan", "free")
        limit = PLAN_LIMITS.get(plan, 1)
        count = self.query_one("SELECT COUNT(*) AS n FROM watchlist WHERE org_id=?", (org_id,))["n"]
        exists = self.query_one("SELECT 1 AS x FROM watchlist WHERE org_id=? AND vendor_id=?", (org_id, vendor_id))
        if not exists and count >= limit:
            return {"ok": False, "error": "plan_limit_reached", "limit": limit, "count": count}
        self.execute("INSERT OR IGNORE INTO watchlist (org_id,vendor_id,added_at) VALUES (?,?,?)",
                     (org_id, vendor_id, added_at))
        return {"ok": True, "limit": limit, "count": count + (0 if exists else 1)}

    def watchlist_remove(self, org_id, vendor_id):
        self.execute("DELETE FROM watchlist WHERE org_id=? AND vendor_id=?", (org_id, vendor_id))

    def watchlist_list(self, org_id):
        return self.query(
            "SELECT v.* FROM watchlist w JOIN vendors v ON v.id=w.vendor_id"
            " WHERE w.org_id=? ORDER BY v.name", (org_id,))

    def orgs_watching(self, vendor_id):
        return [r["org_id"] for r in self.query("SELECT org_id FROM watchlist WHERE vendor_id=?", (vendor_id,))]

    # ---- changes visible to a tenant: only for vendors on their watchlist ----
    def changes_for_org(self, org_id, limit=100):
        return self.query(
            "SELECT c.* FROM changes c JOIN watchlist w ON w.vendor_id=c.vendor_id AND w.org_id=?"
            " ORDER BY c.id DESC LIMIT ?", (org_id, limit))

    def audit(self, actor, action, detail, at):
        self.execute("INSERT INTO audit_log (actor,action,detail,at) VALUES (?,?,?,?)",
                     (actor, action, detail, at))

    def stats(self):
        return {
            "vendors": self.query_one("SELECT COUNT(*) AS n FROM vendors")["n"],
            "documents": self.query_one("SELECT COUNT(*) AS n FROM documents")["n"],
            "snapshots": self.query_one("SELECT COUNT(*) AS n FROM snapshots")["n"],
            "changes": self.query_one("SELECT COUNT(*) AS n FROM changes")["n"],
            "orgs": self.query_one("SELECT COUNT(*) AS n FROM orgs")["n"],
            "material_changes": self.query_one(
                "SELECT COUNT(*) AS n FROM changes WHERE classification='MATERIAL_CHANGE'")["n"],
        }
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

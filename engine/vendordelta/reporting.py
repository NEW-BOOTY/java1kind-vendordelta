# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Phase 6 public discovery: verified-only exports and the weekly report.

Publication discipline (directive Sections 5–6):
- Public exports and the weekly report include ONLY changes whose
  review_status is 'verified'. Unreviewed and false-positive changes never
  appear as findings. Internal counts of excluded changes are reported as
  counts only (no vendor attribution in public artifacts).
- Monitoring status comes from the operational database — never invented.
"""
import json

from .monitor import health


def _bound(value, end=False):
    """Normalize a date-only bound to a full-day timestamp bound."""
    if value and len(value) == 10:
        return value + ("T23:59:59+00:00" if end else "T00:00:00+00:00")
    return value


def verified_changes(store, since=None, until=None):
    rows = store.query(
        "SELECT c.*, v.name AS vendor_name FROM changes c JOIN vendors v ON v.id=c.vendor_id"
        " WHERE c.review_status='verified' ORDER BY c.detected_at")
    if since:
        rows = [r for r in rows if r["detected_at"] >= _bound(since)]
    if until:
        rows = [r for r in rows if r["detected_at"] <= _bound(until, end=True)]
    return rows


def excluded_change_counts(store):
    rows = store.query("SELECT review_status, COUNT(*) AS n FROM changes GROUP BY review_status")
    return {r["review_status"]: r["n"] for r in rows}


def public_export(store, generated_at):
    """Data consumed by the public portal build (status + vendor pages)."""
    vendors = []
    for vendor in store.list_vendors():
        docs = [d for d in store.list_documents() if d["vendor_id"] == vendor["id"]]
        snapshots = store.query_one(
            "SELECT COUNT(*) AS n FROM snapshots s JOIN documents d ON d.id=s.document_id"
            " WHERE d.vendor_id=?", (vendor["id"],))["n"]
        latest = store.query_one(
            "SELECT e.current_hash, e.retrieved_at FROM evidence e WHERE e.vendor_id=?"
            " AND e.classification != 'FETCH_FAILED' ORDER BY e.id DESC LIMIT 1", (vendor["id"],))
        vendors.append({
            "id": vendor["id"], "name": vendor["name"], "website": vendor["website"],
            "verification_status": vendor["verification_status"],
            "robots_status": vendor["robots_status"],
            "documents": [{"category": d["category"], "url": d["url"],
                           "last_checked_at": d["last_checked_at"],
                           "last_status": d["last_status"]} for d in docs],
            "snapshots": snapshots,
            "latest_evidence_hash": latest["current_hash"] if latest else None,
            "latest_successful_check": latest["retrieved_at"] if latest else None,
        })
    changes = [{
        "vendor_id": c["vendor_id"], "vendor_name": c["vendor_name"],
        "classification": c["classification"], "signals": json.loads(c["signals"]),
        "detected_at": c["detected_at"],
    } for c in verified_changes(store)]
    h = health(store)
    return {
        "generated_at": generated_at,
        "coverage_ok_pct": h["coverage_ok_pct"],
        "vendors": vendors,
        "verified_changes": changes,
        "monitoring_limitations": (
            "Static-fetch monitoring only: JavaScript-rendered documents are not monitored. "
            "Pages show only changes that passed human review (review_status = verified)."),
    }


def build_weekly_report(store, week_start, week_end, generated_at):
    """The 'VendorDelta Weekly Vendor Compliance Changes' report (Markdown).

    Local artifact only — external publication remains owner-gated.
    """
    changes = verified_changes(store, since=week_start, until=week_end)
    counts = excluded_change_counts(store)
    h = health(store)
    failing = [d for d in store.list_documents() if "failed" in (d["last_status"] or "")]
    lines = [
        "# VendorDelta Weekly Vendor Compliance Changes",
        "",
        f"**Period:** {week_start} to {week_end}  ",
        f"**Generated:** {generated_at}  ",
        "**Status:** Local draft — not published. External publication requires owner approval.",
        "",
        "## Verified changes",
        "",
    ]
    if not changes:
        lines.append("No verified vendor compliance changes this period.")
        lines.append("")
        lines.append("A quiet report is a real result: it means every detected change "
                     "was either absent, cosmetic, or is still under review — and "
                     "unreviewed detections are never published as findings.")
    for c in changes:
        lines.append(f"- **{c['vendor_name']}** — {c['classification']} "
                     f"({', '.join(json.loads(c['signals'])) or 'no signals'}) — "
                     f"detected {c['detected_at']}. Source evidence is recorded in the "
                     "VendorDelta evidence registry (SHA-256 + Git snapshot).")
    lines += [
        "",
        "## Monitoring coverage",
        "",
        f"- Vendors monitored: {h['vendors']} ({h['documents']} documents)",
        f"- Coverage OK: {h['coverage_ok_pct']}%",
        f"- Documents currently in a failed state: {h['documents_failed']}",
        f"- Evidence snapshots stored: {h['snapshots']}",
        "",
        "## Review pipeline (transparency)",
        "",
        f"- Changes under review (not published): {counts.get('unreviewed', 0)}",
        f"- Changes rejected as false positives (not published): {counts.get('false_positive', 0)}",
        f"- Failing sources right now: {len(failing)}",
        "",
        "---",
        "VendorDelta provides monitoring evidence only. It does not certify SOC 2, "
        "ISO 27001, GDPR, or any other compliance status.",
        "",
        "© 2026 VendorDelta. All rights reserved.",
    ]
    return "\n".join(lines) + "\n"
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

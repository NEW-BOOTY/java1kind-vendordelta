# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Compliance evidence package generator (Module H).

Formats: JSON, CSV, HTML, PDF (minimal stdlib-generated PDF, text-based).
Every package states its coverage honestly (successful vs failed checks) and
carries the disclaimer that VendorDelta provides monitoring evidence and does
not certify SOC 2, ISO 27001, or GDPR compliance.
"""
import csv
import hashlib
import io
import json

DISCLAIMER = ("VendorDelta provides monitoring evidence only. It does not certify "
              "SOC 2, ISO 27001, GDPR, or any other compliance status.")


def build_package(store, org_id, period_start, period_end, generated_at):
    org = store.query_one("SELECT * FROM orgs WHERE id=?", (org_id,))
    vendors = store.watchlist_list(org_id)
    vendor_ids = [v["id"] for v in vendors]
    changes = store.changes_for_org(org_id, limit=1000)
    changes = [c for c in changes if period_start <= c["detected_at"] <= period_end]
    checks_ok = checks_failed = 0
    evidence_rows = []
    if vendor_ids:
        placeholders = ",".join("?" * len(vendor_ids))
        evidence_rows = store.query(
            f"SELECT * FROM evidence WHERE vendor_id IN ({placeholders}) AND retrieved_at>=? AND retrieved_at<=?"
            " ORDER BY retrieved_at", (*vendor_ids, period_start, period_end))
        snaps = store.query(
            f"SELECT s.fetch_status AS fs, COUNT(*) AS n FROM snapshots s JOIN documents d ON d.id=s.document_id"
            f" WHERE d.vendor_id IN ({placeholders}) AND s.retrieved_at>=? AND s.retrieved_at<=? GROUP BY s.fetch_status",
            (*vendor_ids, period_start, period_end))
        for row in snaps:
            if row["fs"] == "ok":
                checks_ok = row["n"]
            elif row["fs"] == "failed":
                checks_failed = row["n"]
    package = {
        "product": "VendorDelta",
        "period": {"start": period_start, "end": period_end},
        "organization": org["name"] if org else None,
        "org_id": org_id,
        "generated_at": generated_at,
        "monitored_vendors": [{"id": v["id"], "name": v["name"]} for v in vendors],
        "monitoring_activity": {"successful_checks": checks_ok, "failed_checks": checks_failed},
        "changes": [
            {"vendor_id": c["vendor_id"], "classification": c["classification"],
             "detected_at": c["detected_at"], "signals": json.loads(c["signals"])}
            for c in changes
        ],
        "material_changes": sum(1 for c in changes if c["classification"] == "MATERIAL_CHANGE"),
        "evidence": [
            {"vendor_id": e["vendor_id"], "source_url": e["source_url"],
             "retrieved_at": e["retrieved_at"], "current_hash": e["current_hash"],
             "previous_hash": e["previous_hash"], "classification": e["classification"],
             "git_commit": e["git_commit"], "integrity": e["integrity_status"]}
            for e in evidence_rows
        ],
        "disclaimer": DISCLAIMER,
    }
    canonical = json.dumps(package, sort_keys=True)
    package["package_integrity_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return package


def to_json(package):
    return json.dumps(package, indent=2)


def to_csv(package):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["vendor_id", "source_url", "retrieved_at", "current_hash", "classification"])
    for row in package["evidence"]:
        writer.writerow([row["vendor_id"], row["source_url"], row["retrieved_at"],
                         row["current_hash"], row["classification"]])
    return buf.getvalue()


def to_html(package):
    rows = "".join(
        f"<tr><td>{e['vendor_id']}</td><td>{e['retrieved_at']}</td>"
        f"<td>{e['classification']}</td><td><code>{e['current_hash'][:16]}…</code></td></tr>"
        for e in package["evidence"])
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>VendorDelta Evidence — {package['organization']}</title></head><body>"
        f"<h1>VendorDelta Monthly Evidence Report</h1>"
        f"<p>Organization: {package['organization']} · Period: {package['period']['start']} to "
        f"{package['period']['end']} · Generated: {package['generated_at']}</p>"
        f"<p>Successful checks: {package['monitoring_activity']['successful_checks']} · "
        f"Failed checks: {package['monitoring_activity']['failed_checks']} · "
        f"Material changes: {package['material_changes']}</p>"
        f"<table border='1' cellspacing='0' cellpadding='4'><tr><th>Vendor</th><th>Retrieved</th>"
        f"<th>Classification</th><th>Hash</th></tr>{rows}</table>"
        f"<p><em>{DISCLAIMER}</em></p>"
        f"<p>Package integrity SHA-256: <code>{package['package_integrity_sha256']}</code></p>"
        "</body></html>")


def _pdf_escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def to_pdf(package):
    """Minimal valid PDF (stdlib only) with the report summary as text."""
    lines = [
        "VendorDelta Monthly Evidence Report",
        f"Organization: {package['organization']}",
        f"Period: {package['period']['start']} to {package['period']['end']}",
        f"Generated: {package['generated_at']}",
        f"Successful checks: {package['monitoring_activity']['successful_checks']}",
        f"Failed checks: {package['monitoring_activity']['failed_checks']}",
        f"Material changes: {package['material_changes']}",
        f"Monitored vendors: {len(package['monitored_vendors'])}",
        f"Integrity SHA-256: {package['package_integrity_sha256']}",
        DISCLAIMER,
    ]
    content = "BT /F1 11 Tf 50 780 Td "
    for i, line in enumerate(lines):
        if i:
            content += "0 -18 Td "
        content += f"({_pdf_escape(line[:110])}) Tj "
    content += "ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n"
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF"
    return out.encode("latin-1", errors="replace")
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

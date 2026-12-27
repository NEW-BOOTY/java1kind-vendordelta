# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Phase 6: verified-only publication discipline, weekly report, public export."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from vendordelta import reporting  # noqa: E402
from vendordelta.store import Store  # noqa: E402

TS = "2026-10-27T10:00:00+00:00"


def make_store():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    store = Store(tmp.name)
    store.upsert_vendor({"id": "acme", "name": "Acme", "website": "https://acme.example",
                         "verification_status": "verified", "created_at": TS,
                         "documents": [{"id": "acme-sub", "category": "subprocessors",
                                        "url": "https://acme.example/sub"}]})
    return store


def add_change(store, classification="MATERIAL_CHANGE", review="unreviewed", at=TS):
    cur = store.execute(
        "INSERT INTO changes (document_id,vendor_id,classification,signals,detected_at,review_status)"
        " VALUES ('acme-sub','acme',?,'[\"subprocessor_change\"]',?,?)",
        (classification, at, review))
    return cur.lastrowid


class TestReviewMigration(unittest.TestCase):
    def test_review_status_column_exists_with_default(self):
        store = make_store()
        cid = add_change(store)
        row = store.query_one("SELECT review_status FROM changes WHERE id=?", (cid,))
        self.assertEqual(row["review_status"], "unreviewed")


class TestVerifiedOnlyPublication(unittest.TestCase):
    def setUp(self):
        self.store = make_store()

    def test_unreviewed_and_false_positive_never_exported(self):
        add_change(self.store, review="unreviewed")
        add_change(self.store, review="false_positive")
        export = reporting.public_export(self.store, TS)
        self.assertEqual(export["verified_changes"], [])
        report = reporting.build_weekly_report(self.store, "2026-10-20", "2026-10-27", TS)
        self.assertIn("No verified vendor compliance changes", report)
        self.assertIn("rejected as false positives (not published): 1", report)

    def test_verified_change_is_published_with_evidence_framing(self):
        add_change(self.store, review="verified")
        export = reporting.public_export(self.store, TS)
        self.assertEqual(len(export["verified_changes"]), 1)
        self.assertEqual(export["verified_changes"][0]["vendor_name"], "Acme")
        report = reporting.build_weekly_report(self.store, "2026-10-20", "2026-10-27", TS)
        self.assertIn("Acme", report)
        self.assertIn("MATERIAL_CHANGE", report)
        self.assertIn("VendorDelta Weekly Vendor Compliance Changes", report)
        self.assertIn("does not certify", report)

    def test_weekly_report_period_filter(self):
        add_change(self.store, review="verified", at="2026-09-01T10:00:00+00:00")
        report = reporting.build_weekly_report(self.store, "2026-10-20", "2026-10-27", TS)
        self.assertIn("No verified vendor compliance changes", report)

    def test_export_carries_real_monitoring_status(self):
        self.store.execute("UPDATE documents SET last_checked_at=?, last_status='ok' WHERE id='acme-sub'", (TS,))
        export = reporting.public_export(self.store, TS)
        vendor = export["vendors"][0]
        self.assertEqual(vendor["documents"][0]["last_status"], "ok")
        self.assertEqual(vendor["documents"][0]["last_checked_at"], TS)
        self.assertIn("coverage_ok_pct", export)
        self.assertIn("JavaScript-rendered", export["monitoring_limitations"])


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

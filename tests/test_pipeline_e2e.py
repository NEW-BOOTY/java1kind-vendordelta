# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""End-to-end: registry -> fetch -> normalize -> snapshot -> classify ->
watchlist match -> notification queue -> dashboard data -> evidence report.
Fixture transport only; no live network.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from vendordelta import auth, evidence, fetcher, monitor  # noqa: E402
from vendordelta.security import validate_url  # noqa: E402
from vendordelta.store import Store  # noqa: E402

fetcher.validate_url = lambda url, allow_http=False: validate_url(  # noqa: E731
    url, allow_http=allow_http, resolver=lambda host: ["93.184.216.34"])
monitor.fetch.__globals__["validate_url"] = fetcher.validate_url

V1 = (b"<html><body><nav>menu</nav><h1>Sub-processors</h1>"
      b"<p>Acme Hosting is a sub-processor. Data processed in the EU.</p>"
      b"<p>We retain data for 30 days.</p></body></html>")
V2 = (b"<html><body><nav>menu</nav><h1>Sub-processors</h1>"
      b"<p>Acme Hosting is a sub-processor. Data processed in the EU.</p>"
      b"<p>NewCorp Analytics is a sub-processor. Data processed in the US.</p>"
      b"<p>We retain data for 30 days.</p></body></html>")

STATE = {"body": V1, "fail": False}


def transport(url, headers):
    if url.endswith("/robots.txt"):
        return 200, {}, b"User-agent: *\nAllow: /\n"
    if STATE["fail"]:
        return 503, {}, b"down"
    if headers.get("If-None-Match") == '"v1"' and STATE["body"] is V1:
        return 304, {}, b""
    return 200, {"Content-Type": "text/html", "ETag": '"v1"'}, STATE["body"]


class TestPipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        self.store = Store(tmp.name)
        self.evidence_dir = tempfile.mkdtemp()
        self.store.upsert_vendor({"id": "acme", "name": "Acme", "website": "https://acme.example.test",
                                  "verification_status": "verified", "created_at": "2026-10-27T09:00:00+00:00",
                                  "documents": [{"id": "acme-sub", "category": "subprocessors",
                                                 "url": "https://acme.example.test/subprocessors"}]})
        self.org = auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")
        self.store.watchlist_add(self.org["org_id"], "acme", "2026-10-27T09:00:00+00:00")
        STATE["body"] = V1
        STATE["fail"] = False

    def run_at(self, at):
        return monitor.run_monitoring(self.store, self.evidence_dir, transport=transport, at=at)

    def test_full_pipeline(self):
        # Run 1: initial snapshot
        result = self.run_at("2026-10-27T10:00:00+00:00")
        self.assertEqual(result["ok"], 1)
        snap = self.store.latest_snapshot("acme-sub")
        self.assertIsNotNone(snap)
        self.assertEqual(len(snap["content_hash"]), 64)
        self.assertTrue(snap["git_commit"], "evidence snapshot must be committed to Git")

        # Run 2 (next hour): no change, ETag 304 path and hash path both safe
        result = self.run_at("2026-10-27T11:00:00+00:00")
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM changes")["n"], 0)

        # Run 3: material change — new sub-processor added
        STATE["body"] = V2
        self.store.execute("UPDATE documents SET etag=NULL WHERE id='acme-sub'")
        result = self.run_at("2026-10-27T12:00:00+00:00")
        self.assertEqual(result["material"], 1)
        change = self.store.query_one("SELECT * FROM changes")
        self.assertEqual(change["classification"], "MATERIAL_CHANGE")
        self.assertIn("subprocessor_change", change["signals"])
        # Watchlist match -> notification queued for the watching org only
        notes = self.store.query("SELECT * FROM notifications WHERE kind='material_change'")
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["org_id"], self.org["org_id"])
        # Evidence record references hashes + git commit
        ev = self.store.query_one("SELECT * FROM evidence ORDER BY id DESC LIMIT 1")
        self.assertEqual(ev["classification"], "MATERIAL_CHANGE")
        self.assertTrue(ev["git_commit"])
        self.assertNotEqual(ev["current_hash"], ev["previous_hash"])
        # Evidence package for the tenant includes the change
        pkg = evidence.build_package(self.store, self.org["org_id"],
                                     "2026-10-01", "2026-10-31", "2026-10-31T00:00:00+00:00")
        self.assertEqual(pkg["material_changes"], 1)

    def test_fetch_failure_classified_not_faked(self):
        self.run_at("2026-10-27T10:00:00+00:00")
        STATE["fail"] = True
        result = self.run_at("2026-10-27T11:00:00+00:00")
        self.assertEqual(result["failed"], 1)
        ev = self.store.query_one("SELECT * FROM evidence ORDER BY id DESC LIMIT 1")
        self.assertEqual(ev["classification"], "FETCH_FAILED")
        doc = self.store.get_document("acme-sub")
        self.assertIn("fetch_failed", doc["last_status"])

    def test_duplicate_job_skipped(self):
        self.run_at("2026-10-27T10:00:00+00:00")
        again = self.run_at("2026-10-27T10:30:00+00:00")  # same hourly bucket
        self.assertTrue(again["skipped"])

    def test_health_counts(self):
        self.run_at("2026-10-27T10:00:00+00:00")
        h = monitor.health(self.store)
        self.assertEqual(h["vendors"], 1)
        self.assertEqual(h["documents_ok"], 1)
        self.assertEqual(h["snapshots"], 1)


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

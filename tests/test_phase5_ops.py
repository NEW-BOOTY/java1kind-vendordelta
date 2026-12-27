# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Phase 5: scheduler, retry queue, dead letters, metrics, failure recovery,
automated backup/restore. Fixture transport only (plus temp Git evidence)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from vendordelta import backup as backup_mod  # noqa: E402
from vendordelta import fetcher, monitor, ops, scheduler  # noqa: E402
from vendordelta.security import validate_url  # noqa: E402
from vendordelta.store import Store  # noqa: E402

fetcher.validate_url = lambda url, allow_http=False: validate_url(  # noqa: E731
    url, allow_http=allow_http, resolver=lambda host: ["93.184.216.34"])
monitor.fetch.__globals__["validate_url"] = fetcher.validate_url

PAGE = b"<html><body><h1>Sub-processors</h1><p>Acme Hosting is a sub-processor.</p></body></html>"
STATE = {"fail": False}


def transport(url, headers):
    if url.endswith("/robots.txt"):
        return 200, {}, b"User-agent: *\nAllow: /\n"
    if STATE["fail"]:
        return 503, {}, b"down"
    return 200, {"Content-Type": "text/html"}, PAGE


T0 = "2026-10-27T10:00:00+00:00"


def make_store():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    store = Store(tmp.name)
    store.upsert_vendor({"id": "acme", "name": "Acme", "website": "https://acme.example.test",
                         "verification_status": "verified", "created_at": T0,
                         "documents": [{"id": "acme-sub", "category": "subprocessors",
                                        "url": "https://acme.example.test/subprocessors"}]})
    return store


class TestRetryQueue(unittest.TestCase):
    def setUp(self):
        self.store = make_store()
        self.evidence_dir = tempfile.mkdtemp()
        STATE["fail"] = False

    def test_failed_fetch_queued_then_recovers(self):
        STATE["fail"] = True
        result = monitor.run_monitoring(self.store, self.evidence_dir, transport=transport, at=T0)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["retries_queued"], 1)
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM retry_queue")["n"], 1)
        # Vendor recovers; retry (due time forced) succeeds and dequeues.
        STATE["fail"] = False
        self.store.execute("UPDATE retry_queue SET next_attempt_at=?", (T0,))
        out = ops.process_retries(self.store, self.evidence_dir, at="2026-10-27T10:05:00+00:00",
                                  transport=transport)
        self.assertEqual(out["succeeded"], 1)
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM retry_queue")["n"], 0)
        self.assertIsNotNone(self.store.latest_snapshot("acme-sub"))

    def test_dead_letter_after_max_attempts_with_alert(self):
        ops.enqueue_retry(self.store, "fetch", "acme-sub", T0, "http_503", max_attempts=2)
        STATE["fail"] = True
        self.store.execute("UPDATE retry_queue SET next_attempt_at=?", (T0,))
        ops.process_retries(self.store, self.evidence_dir, at=T0, transport=transport)
        self.store.execute("UPDATE retry_queue SET next_attempt_at=?", (T0,))
        out = ops.process_retries(self.store, self.evidence_dir, at=T0, transport=transport)
        self.assertEqual(out["dead_lettered"], 1)
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM dead_letters")["n"], 1)
        alerts = self.store.query("SELECT * FROM ops_alerts WHERE kind='dead_letter'")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM retry_queue")["n"], 0)

    def test_enqueue_is_idempotent_per_ref(self):
        self.assertTrue(ops.enqueue_retry(self.store, "fetch", "acme-sub", T0, "x"))
        self.assertFalse(ops.enqueue_retry(self.store, "fetch", "acme-sub", T0, "x"))
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM retry_queue")["n"], 1)

    def test_not_due_retries_untouched(self):
        ops.enqueue_retry(self.store, "fetch", "acme-sub", T0, "x")
        out = ops.process_retries(self.store, self.evidence_dir, at=T0, transport=transport)
        self.assertEqual(out["due"], 0)


class TestScheduler(unittest.TestCase):
    def setUp(self):
        self.store = make_store()
        self.evidence_dir = tempfile.mkdtemp()
        STATE["fail"] = False

    def test_first_tick_runs_all_jobs(self):
        out = scheduler.tick(self.store, self.evidence_dir, at=T0, transport=transport)
        self.assertFalse(out["locked"])
        for job in ("monitor", "retries", "digest", "evidence", "healthcheck"):
            self.assertEqual(out["ran"][job]["status"], "completed", job)
        state = self.store.query("SELECT job_name FROM scheduler_state")
        self.assertEqual(len(state), 5)

    def test_second_tick_not_due(self):
        scheduler.tick(self.store, self.evidence_dir, at=T0, transport=transport)
        out = scheduler.tick(self.store, self.evidence_dir, at="2026-10-27T10:05:00+00:00",
                             transport=transport)
        self.assertEqual(out["ran"]["monitor"], {"skipped": "not_due"})
        self.assertEqual(out["ran"]["retries"], {"skipped": "not_due"})

    def test_missed_schedule_detected_and_caught_up(self):
        scheduler.tick(self.store, self.evidence_dir, at=T0, jobs=["monitor"], transport=transport)
        out = scheduler.tick(self.store, self.evidence_dir, at="2026-10-27T15:00:00+00:00",
                             jobs=["monitor"], transport=transport)
        self.assertGreaterEqual(out["ran"]["monitor"]["missed_before_run"], 3)
        state = self.store.query_one("SELECT * FROM scheduler_state WHERE job_name='monitor'")
        self.assertGreaterEqual(state["missed_count"], 3)
        alerts = self.store.query("SELECT * FROM ops_alerts WHERE kind='schedule_missed'")
        self.assertEqual(len(alerts), 1)

    def test_lock_blocks_overlap_and_stale_lock_taken_over(self):
        self.store.execute("INSERT INTO scheduler_lock (id,holder,heartbeat_at) VALUES (1,'other-host',?)", (T0,))
        out = scheduler.tick(self.store, self.evidence_dir, at="2026-10-27T10:05:00+00:00", holder="me")
        self.assertTrue(out["locked"])
        # Heartbeat 2h old -> stale, takeover allowed and alerted
        out = scheduler.tick(self.store, self.evidence_dir, at="2026-10-27T12:00:00+00:00",
                             jobs=["healthcheck"], holder="me")
        self.assertFalse(out["locked"])
        alerts = self.store.query("SELECT * FROM ops_alerts WHERE kind='scheduler_lock_takeover'")
        self.assertEqual(len(alerts), 1)

    def test_repeated_monitor_runs_no_duplicate_changes(self):
        for hour in ("10", "11", "12"):
            scheduler.tick(self.store, self.evidence_dir,
                           at=f"2026-10-27T{hour}:00:00+00:00", jobs=["monitor"],
                           transport=transport)
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM snapshots")["n"], 1)
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM changes")["n"], 0)
        h = monitor.health(self.store)
        self.assertEqual(h["coverage_ok_pct"], 100.0)

    def test_metrics_recorded(self):
        scheduler.tick(self.store, self.evidence_dir, at=T0, jobs=["monitor", "healthcheck"],
                       transport=transport)
        names = {m["name"] for m in ops.latest_metrics(self.store)}
        self.assertIn("monitor.coverage_ok_pct", names)
        self.assertIn("health.coverage_ok_pct", names)


class TestBackupRestore(unittest.TestCase):
    def test_backup_verify_restore_roundtrip(self):
        store = make_store()
        evidence_dir = tempfile.mkdtemp()
        monitor.run_monitoring(store, evidence_dir, transport=transport, at=T0)
        backups_dir = tempfile.mkdtemp()
        result = backup_mod.create_backup(store.db_path, evidence_dir, backups_dir, at=T0)
        check = backup_mod.verify_backup(result["backup_dir"])
        self.assertTrue(check["ok"])
        self.assertEqual(check["manifest"]["row_counts"]["vendors"], 1)
        # Restore into a fresh location and compare
        restore_dir = tempfile.mkdtemp()
        restored_db = str(Path(restore_dir) / "restored.db")
        restored_evidence = str(Path(restore_dir) / "evidence")
        out = backup_mod.restore_backup(result["backup_dir"], restored_db, restored_evidence)
        self.assertTrue(out["ok"])
        restored = Store(restored_db)
        self.assertEqual(len(restored.list_vendors()), 1)
        self.assertEqual(restored.query_one("SELECT COUNT(*) AS n FROM snapshots")["n"], 1)
        self.assertTrue((Path(restored_evidence) / ".git").exists())

    def test_corrupt_backup_refused(self):
        store = make_store()
        backups_dir = tempfile.mkdtemp()
        result = backup_mod.create_backup(store.db_path, tempfile.mkdtemp(), backups_dir, at=T0)
        db_file = Path(result["backup_dir"]) / "vendordelta.db"
        db_file.write_bytes(db_file.read_bytes() + b"corruption")
        check = backup_mod.verify_backup(result["backup_dir"])
        self.assertFalse(check["ok"])
        out = backup_mod.restore_backup(result["backup_dir"],
                                        str(Path(tempfile.mkdtemp()) / "x.db"), tempfile.mkdtemp())
        self.assertFalse(out["ok"])

    def test_prune_keeps_newest(self):
        backups_dir = Path(tempfile.mkdtemp())
        for i in range(9):
            (backups_dir / f"backup-2026102{i}").mkdir()
        result = backup_mod.prune_backups(backups_dir, keep=7)
        self.assertEqual(len(result["removed"]), 2)
        self.assertEqual(len(list(backups_dir.glob("backup-*"))), 7)


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

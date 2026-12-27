# Copyright © 2026 Devin B. Royal. All Rights Reserved.
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from vendordelta import auth, billing, evidence, notify  # noqa: E402
from vendordelta.store import Store  # noqa: E402

SECRET = "whsec_test_fixture_secret"
PRICE_MAP = {"starter": "price_starter_test", "team": "price_team_test"}
TS = "2026-10-27T10:00:00+00:00"


def make_store():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    return Store(tmp.name)


def signed_event(event):
    raw = json.dumps(event).encode()
    header = billing.sign_payload(raw, SECRET, int(time.time()))
    return raw, header


def subscription_event(event_id, etype, org_marker=None, status="active", price="price_starter_test"):
    return {
        "id": event_id, "type": etype, "livemode": False,
        "data": {"object": {
            "id": "sub_test_123", "customer": "cus_test_123", "status": status,
            "client_reference_id": org_marker,
            "items": {"data": [{"price": {"id": price}}]},
            "current_period_end": 1794000000,
        }},
    }


class TestWebhookSignature(unittest.TestCase):
    def test_valid_signature(self):
        raw, header = signed_event({"id": "evt_1"})
        ok, _ = billing.verify_signature(raw, header, SECRET)
        self.assertTrue(ok)

    def test_tampered_body_rejected(self):
        raw, header = signed_event({"id": "evt_1"})
        ok, reason = billing.verify_signature(raw + b" ", header, SECRET)
        self.assertFalse(ok)
        self.assertEqual(reason, "signature_mismatch")

    def test_expired_timestamp_rejected(self):
        raw = json.dumps({"id": "evt_1"}).encode()
        header = billing.sign_payload(raw, SECRET, int(time.time()) - 3600)
        ok, reason = billing.verify_signature(raw, header, SECRET)
        self.assertFalse(ok)
        self.assertEqual(reason, "timestamp_outside_tolerance")

    def test_missing_signature_rejected(self):
        ok, _ = billing.verify_signature(b"{}", "", SECRET)
        self.assertFalse(ok)


class TestBillingLifecycle(unittest.TestCase):
    def setUp(self):
        self.store = make_store()
        self.org = auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")

    def test_checkout_then_subscription_activates_starter(self):
        checkout = subscription_event("evt_checkout", "checkout.session.completed",
                                      org_marker=str(self.org["org_id"]))
        self.assertEqual(billing.process_event(self.store, checkout, PRICE_MAP, TS), "processed")
        sub = subscription_event("evt_sub", "customer.subscription.created")
        self.assertEqual(billing.process_event(self.store, sub, PRICE_MAP, TS), "processed")
        org = self.store.query_one("SELECT * FROM orgs WHERE id=?", (self.org["org_id"],))
        self.assertEqual(org["plan"], "starter")
        self.assertEqual(billing.entitlement_limit(self.store, self.org["org_id"]), 25)

    def test_duplicate_event_idempotent(self):
        event = subscription_event("evt_dup", "customer.subscription.created")
        billing.process_event(self.store, event, PRICE_MAP, TS)
        self.assertEqual(billing.process_event(self.store, event, PRICE_MAP, TS), "duplicate")
        self.assertEqual(self.store.query_one("SELECT COUNT(*) AS n FROM billing_events")["n"], 1)

    def test_livemode_event_rejected(self):
        event = subscription_event("evt_live", "customer.subscription.created")
        event["livemode"] = True
        self.assertEqual(billing.process_event(self.store, event, PRICE_MAP, TS), "rejected_live_mode")

    def test_payment_failed_then_cancel(self):
        billing.process_event(self.store, subscription_event("evt_c", "checkout.session.completed",
                                                             org_marker=str(self.org["org_id"])), PRICE_MAP, TS)
        billing.process_event(self.store, subscription_event("evt_s", "customer.subscription.created"), PRICE_MAP, TS)
        billing.process_event(self.store, subscription_event("evt_f", "invoice.payment_failed"), PRICE_MAP, TS)
        org = self.store.query_one("SELECT * FROM orgs WHERE id=?", (self.org["org_id"],))
        self.assertEqual(org["subscription_status"], "past_due")
        billing.process_event(self.store, subscription_event("evt_d", "customer.subscription.deleted",
                                                             status="canceled"), PRICE_MAP, TS)
        org = self.store.query_one("SELECT * FROM orgs WHERE id=?", (self.org["org_id"],))
        self.assertEqual(org["plan"], "free")
        self.assertEqual(billing.entitlement_limit(self.store, self.org["org_id"]), 1)

    def test_checkout_payload_test_mode_only(self):
        result = billing.build_checkout_payload(self.org["org_id"], "team", PRICE_MAP, "https://x/s", "https://x/c")
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "test")
        self.assertEqual(result["payload"]["line_items"][0]["price"], "price_team_test")
        bad = billing.build_checkout_payload(self.org["org_id"], "team", {"team": ""}, "https://x/s", "https://x/c")
        self.assertFalse(bad["ok"])


class TestNotifyAndEvidence(unittest.TestCase):
    def setUp(self):
        self.store = make_store()
        self.org = auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")
        self.store.upsert_vendor({"id": "acme", "name": "Acme", "website": "https://acme.example",
                                  "verification_status": "verified", "created_at": TS,
                                  "documents": [{"id": "acme-sub", "category": "subprocessors",
                                                 "url": "https://acme.example/sub"}]})

    def test_queue_dedupe_and_console_delivery(self):
        payload = {"change_id": 1}
        self.assertTrue(notify.queue_notification(self.store, self.org["org_id"], "material_change", "k1", payload, TS)["queued"])
        self.assertFalse(notify.queue_notification(self.store, self.org["org_id"], "material_change", "k1", payload, TS)["queued"])
        log = []
        result = notify.deliver_pending(self.store, TS, console_log=log)
        self.assertEqual(result["delivered_console"], 1)
        self.assertEqual(len(log), 1)
        row = self.store.query_one("SELECT status FROM notifications")
        self.assertEqual(row["status"], "delivered_console")  # honestly labeled, not 'sent'

    def test_unsubscribed_gets_nothing(self):
        self.store.execute("UPDATE notification_prefs SET unsubscribed=1 WHERE org_id=?", (self.org["org_id"],))
        result = notify.queue_notification(self.store, self.org["org_id"], "material_change", "k2", {}, TS)
        self.assertFalse(result["queued"])
        self.assertEqual(result["reason"], "unsubscribed")

    def test_evidence_package_all_formats(self):
        self.store.execute("UPDATE orgs SET plan='team' WHERE id=?", (self.org["org_id"],))
        self.store.watchlist_add(self.org["org_id"], "acme", TS)
        self.store.execute(
            "INSERT INTO evidence (vendor_id,document_id,source_url,retrieved_at,current_hash,classification,processing_version)"
            " VALUES ('acme','acme-sub','https://acme.example/sub',?,'abc123','MATERIAL_CHANGE','vendordelta-engine-1.0.0')",
            (TS,))
        pkg = evidence.build_package(self.store, self.org["org_id"], "2026-10-01", "2026-10-31", TS)
        self.assertEqual(pkg["organization"], "Org A")
        self.assertEqual(len(pkg["evidence"]), 1)
        self.assertEqual(len(pkg["package_integrity_sha256"]), 64)
        self.assertIn("does not certify", pkg["disclaimer"])
        self.assertIn("abc123", evidence.to_csv(pkg))
        self.assertIn("VendorDelta Monthly Evidence Report", evidence.to_html(pkg))
        pdf = evidence.to_pdf(pkg)
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn(b"%%EOF", pdf)
        json.loads(evidence.to_json(pkg))


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

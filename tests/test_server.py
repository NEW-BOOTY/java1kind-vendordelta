# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""HTTP integration tests against the real application server (local port)."""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test_fixture_secret"
os.environ["CRON_SECRET"] = "cron-test-secret"
os.environ["STRIPE_PRICE_STARTER"] = "price_starter_test"
os.environ["STRIPE_PRICE_TEAM"] = "price_team_test"

from vendordelta import billing  # noqa: E402
from vendordelta.server import make_handler  # noqa: E402
from vendordelta.store import Store  # noqa: E402


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        cls.store = Store(tmp.name)
        cls.store.upsert_vendor({"id": "acme", "name": "Acme", "website": "https://acme.example",
                                 "verification_status": "verified",
                                 "created_at": "2026-10-27T09:00:00+00:00",
                                 "documents": [{"id": "acme-sub", "category": "subprocessors",
                                                "url": "https://acme.example/sub"}]})
        handler = make_handler(cls.store, tempfile.mkdtemp(), {})
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def req(self, method, path, body=None, headers=None, form=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = dict(headers or {})
        data = body
        if form and isinstance(body, dict):
            from urllib.parse import urlencode
            data = urlencode(body)
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        return resp.status, dict(resp.getheaders()), payload

    def test_public_pages(self):
        for path in ("/", "/pricing", "/vendors", "/privacy", "/terms", "/support", "/health"):
            status, _h, body = self.req("GET", path)
            self.assertEqual(status, 200, path)
        status, _h, body = self.req("GET", "/health")
        self.assertEqual(json.loads(body)["vendors"], 1)

    def test_register_login_dashboard_watchlist_flow(self):
        status, headers, _ = self.req("POST", "/api/register",
                                      {"org_name": "Web Org", "email": "web@example.com",
                                       "password": "password-1234"}, form=True)
        self.assertEqual(status, 302)
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        status, _h, body = self.req("GET", "/dashboard", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn(b"Web Org", body)
        status, _h, _ = self.req("POST", "/api/watchlist/add", {"vendor_id": "acme"},
                                 headers={"Cookie": cookie}, form=True)
        self.assertEqual(status, 302)
        status, _h, body = self.req("GET", "/api/watchlist", headers={"Cookie": cookie})
        self.assertEqual(len(json.loads(body)["watchlist"]), 1)
        # Second org cannot see first org's watchlist
        status, headers2, _ = self.req("POST", "/api/register",
                                       {"org_name": "Other", "email": "other@example.com",
                                        "password": "password-1234"}, form=True)
        cookie2 = headers2["Set-Cookie"].split(";")[0]
        status, _h, body = self.req("GET", "/api/watchlist", headers={"Cookie": cookie2})
        self.assertEqual(len(json.loads(body)["watchlist"]), 0)

    def test_unauthenticated_dashboard_redirects(self):
        status, headers, _ = self.req("GET", "/dashboard")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], "/login")

    def test_webhook_signed_processed_and_tampered_rejected(self):
        event = {"id": "evt_http_1", "type": "customer.subscription.created", "livemode": False,
                 "data": {"object": {"id": "sub_x", "customer": "cus_x", "status": "active",
                                     "items": {"data": [{"price": {"id": "price_team_test"}}]}}}}
        raw = json.dumps(event).encode()
        header = billing.sign_payload(raw, "whsec_test_fixture_secret", int(time.time()))
        status, _h, body = self.req("POST", "/api/stripe/webhook", body=raw,
                                    headers={"Stripe-Signature": header, "Content-Type": "application/json"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "processed")
        status, _h, _ = self.req("POST", "/api/stripe/webhook", body=raw + b"x",
                                 headers={"Stripe-Signature": header, "Content-Type": "application/json"})
        self.assertEqual(status, 400)
        # Replay of the same event is a duplicate, not a re-processing
        status, _h, body = self.req("POST", "/api/stripe/webhook", body=raw,
                                    headers={"Stripe-Signature": header, "Content-Type": "application/json"})
        self.assertEqual(json.loads(body)["status"], "duplicate")

    def test_monitor_endpoint_requires_cron_secret(self):
        status, _h, _ = self.req("POST", "/api/monitor/run", body=b"{}")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

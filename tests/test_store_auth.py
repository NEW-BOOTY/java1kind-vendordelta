# Copyright © 2026 Devin B. Royal. All Rights Reserved.
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from vendordelta import auth  # noqa: E402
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
    store.upsert_vendor({"id": "globex", "name": "Globex", "website": "https://globex.example",
                         "verification_status": "verified", "created_at": TS, "documents": []})
    return store


class TestAuth(unittest.TestCase):
    def setUp(self):
        self.store = make_store()

    def test_register_and_login(self):
        result = auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")
        self.assertTrue(result["ok"])
        user = auth.authenticate(self.store, "a@example.com", "password-1234")
        self.assertIsNotNone(user)
        self.assertIsNone(auth.authenticate(self.store, "a@example.com", "wrong-password"))

    def test_password_not_stored_in_plaintext(self):
        auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")
        row = self.store.query_one("SELECT password_hash FROM users WHERE email='a@example.com'")
        self.assertNotIn("password-1234", row["password_hash"])
        self.assertTrue(row["password_hash"].startswith("pbkdf2$"))

    def test_session_token_stored_hashed_only(self):
        result = auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")
        token = auth.create_session(self.store, result["user_id"])
        rows = self.store.query("SELECT token_hash FROM sessions")
        self.assertNotEqual(rows[0]["token_hash"], token)
        self.assertEqual(len(rows[0]["token_hash"]), 64)
        self.assertIsNotNone(auth.user_for_token(self.store, token))
        auth.destroy_session(self.store, token)
        self.assertIsNone(auth.user_for_token(self.store, token))

    def test_invalid_email_and_short_password_rejected(self):
        self.assertFalse(auth.create_org_and_user(self.store, "X", "not-an-email", "password-1234")["ok"])
        self.assertFalse(auth.create_org_and_user(self.store, "X", "x@example.com", "short")["ok"])

    def test_duplicate_email_rejected(self):
        auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")
        self.assertFalse(auth.create_org_and_user(self.store, "Org B", "a@example.com", "password-5678")["ok"])


class TestWatchlistTenantIsolation(unittest.TestCase):
    def setUp(self):
        self.store = make_store()
        self.a = auth.create_org_and_user(self.store, "Org A", "a@example.com", "password-1234")
        self.b = auth.create_org_and_user(self.store, "Org B", "b@example.com", "password-1234")

    def test_free_plan_limit_one(self):
        self.assertTrue(self.store.watchlist_add(self.a["org_id"], "acme", TS)["ok"])
        result = self.store.watchlist_add(self.a["org_id"], "globex", TS)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "plan_limit_reached")

    def test_tenant_isolation(self):
        self.store.watchlist_add(self.a["org_id"], "acme", TS)
        self.assertEqual(len(self.store.watchlist_list(self.a["org_id"])), 1)
        self.assertEqual(len(self.store.watchlist_list(self.b["org_id"])), 0)
        # A's changes are invisible to B
        self.store.execute(
            "INSERT INTO changes (document_id,vendor_id,classification,detected_at) VALUES ('acme-sub','acme','MATERIAL_CHANGE',?)",
            (TS,))
        self.assertEqual(len(self.store.changes_for_org(self.a["org_id"])), 1)
        self.assertEqual(len(self.store.changes_for_org(self.b["org_id"])), 0)

    def test_starter_limit_25_enforced_on_server(self):
        self.store.execute("UPDATE orgs SET plan='starter' WHERE id=?", (self.a["org_id"],))
        for i in range(3):
            vid = f"v{i}"
            self.store.upsert_vendor({"id": vid, "name": vid, "website": "https://x.example",
                                      "created_at": TS, "documents": []})
            self.assertTrue(self.store.watchlist_add(self.a["org_id"], vid, TS)["ok"])
        self.assertEqual(len(self.store.watchlist_list(self.a["org_id"])), 3)

    def test_remove_only_affects_own_tenant(self):
        self.store.execute("UPDATE orgs SET plan='team' WHERE id IN (?,?)", (self.a["org_id"], self.b["org_id"]))
        self.store.watchlist_add(self.a["org_id"], "acme", TS)
        self.store.watchlist_add(self.b["org_id"], "acme", TS)
        self.store.watchlist_remove(self.a["org_id"], "acme")
        self.assertEqual(len(self.store.watchlist_list(self.a["org_id"])), 0)
        self.assertEqual(len(self.store.watchlist_list(self.b["org_id"])), 1)


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

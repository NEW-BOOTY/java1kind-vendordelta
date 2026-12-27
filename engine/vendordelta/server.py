# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""VendorDelta customer application server (Module I) — stdlib HTTP.

Local/staging server for Phases 1–4. The production target is Cloudflare
Pages + D1 with the same schema and contracts (see docs/DEPLOYMENT.md);
this server is the verified local implementation of those contracts.
Security: HttpOnly SameSite=Lax session cookies, hashed session tokens,
server-side tenant scoping on every customer route, no secrets logged.
"""
import json
import os
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import billing, evidence
from .auth import (authenticate, create_org_and_user, create_session,
                   destroy_session, now_iso, user_for_token)
from .monitor import health, run_monitoring
from .notify import deliver_pending

FOOTER = "<footer><p>© 2026 VendorDelta. All rights reserved.</p></footer>"
DISCLAIMER = ("VendorDelta provides monitoring evidence only. It does not certify SOC 2, "
              "ISO 27001, GDPR, or any other compliance status.")


def page(title, body):
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{title} — VendorDelta</title>"
            "<style>body{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem}"
            "nav a{margin-right:1rem}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:.35rem .6rem}"
            ".card{border:1px solid #ddd;border-radius:8px;padding:1rem;margin:1rem 0}</style></head>"
            f"<body><nav><a href='/'>VendorDelta</a><a href='/pricing'>Pricing</a>"
            "<a href='/vendors'>Vendor directory</a><a href='/dashboard'>Dashboard</a>"
            "<a href='/support'>Support</a></nav>"
            f"<main>{body}</main>{FOOTER}</body></html>")


def make_handler(store, evidence_dir, config):
    price_map = {"starter": os.environ.get("STRIPE_PRICE_STARTER", ""),
                 "team": os.environ.get("STRIPE_PRICE_TEAM", "")}
    webhook_secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    cron_secret = os.environ.get("CRON_SECRET", "")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # keep logs free of query secrets
            pass

        def _send(self, code, body, content_type="text/html; charset=utf-8", headers=None):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, code, obj, headers=None):
            self._send(code, json.dumps(obj), "application/json", headers)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if length else b""

        def _form(self):
            return {k: v[0] for k, v in parse_qs(self._body().decode("utf-8", "replace")).items()}

        def _user(self):
            cookie = SimpleCookie(self.headers.get("Cookie") or "")
            morsel = cookie.get("vd_session")
            return user_for_token(store, morsel.value if morsel else None), (morsel.value if morsel else None)

        # ---------- public ----------
        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            if path == "/health":
                return self._json(200, {"status": "ok", **health(store)})
            if path == "/api/ops":
                if not cron_secret or self.headers.get("X-Cron-Secret") != cron_secret:
                    return self._json(401, {"error": "unauthorized"})
                from .ops import latest_metrics
                from .scheduler import scheduler_status
                return self._json(200, {"health": health(store),
                                        "metrics": latest_metrics(store),
                                        "scheduler": scheduler_status(store)})
            if path == "/":
                s = store.stats()
                return self._send(200, page("Vendor compliance change monitoring",
                    "<h1>VendorDelta — vendor compliance change monitoring</h1>"
                    "<p>We monitor public subprocessor, privacy, and DPA pages for the SaaS vendors "
                    "you depend on, detect meaningful changes, keep SHA-256 evidence, and alert you.</p>"
                    f"<div class='card'><strong>{s['vendors']}</strong> verified vendors monitored · "
                    f"<strong>{s['snapshots']}</strong> evidence snapshots · "
                    f"<strong>{s['material_changes']}</strong> material changes detected</div>"
                    "<p><a href='/register'>Start monitoring</a> · <a href='/vendors'>Browse the vendor directory</a></p>"
                    f"<p><em>{DISCLAIMER}</em></p>"))
            if path == "/pricing":
                return self._send(200, page("Pricing",
                    "<h1>Pricing</h1>"
                    "<div class='card'><h2>Starter — $19/month</h2><p>25 monitored vendors · email alerts · "
                    "weekly digest · basic change history</p></div>"
                    "<div class='card'><h2>Team — $49/month</h2><p>100 monitored vendors · email alerts · "
                    "weekly digest · Slack notifications · monthly evidence PDF · extended change history</p></div>"
                    "<div class='card'><h2>Free — $0</h2><p>1 monitored vendor · weekly digest</p></div>"
                    "<p>Billing is in Stripe <strong>test mode</strong> during engineering. No live charges.</p>"))
            if path == "/vendors":
                vendors = store.list_vendors()
                rows = "".join(
                    f"<tr><td>{v['name']}</td><td>{v['verification_status']}</td>"
                    f"<td><a href='{v['website']}'>official site</a></td></tr>" for v in vendors)
                return self._send(200, page("Vendor directory",
                    f"<h1>Monitored vendor directory</h1><table><tr><th>Vendor</th><th>Verification</th><th>Source</th></tr>{rows}</table>"))
            if path == "/api/vendors":
                return self._json(200, {"vendors": store.list_vendors(),
                                        "documents": store.list_documents()})
            if path in ("/privacy", "/terms"):
                kind = "Privacy Policy" if path == "/privacy" else "Terms of Service"
                return self._send(200, page(kind,
                    f"<h1>{kind}</h1><p><strong>DRAFT — pending owner legal review. Not yet published as "
                    "binding terms.</strong></p><p>VendorDelta monitors publicly available vendor "
                    "compliance documents. Customer watchlists and account data are never sold. "
                    f"{DISCLAIMER}</p>"))
            if path == "/support":
                return self._send(200, page("Support",
                    "<h1>Support</h1><p>Product site: java1kind.xyz · VendorDelta support is handled "
                    "through the JAVA1KIND™ support channel. Response targets are published with the "
                    "production launch.</p>"))
            if path in ("/register", "/login"):
                kind = "Register" if path == "/register" else "Log in"
                org_field = "<label>Organization <input name='org_name' required></label><br>" if path == "/register" else ""
                return self._send(200, page(kind,
                    f"<h1>{kind}</h1><form method='post' action='/api{path}'>{org_field}"
                    "<label>Email <input name='email' type='email' required></label><br>"
                    "<label>Password <input name='password' type='password' required></label><br>"
                    f"<button type='submit'>{kind}</button></form>"))
            # ---------- authenticated ----------
            user, token = self._user()
            if path in ("/dashboard", "/watchlist", "/changes", "/reports", "/settings",
                        "/api/watchlist", "/api/changes", "/api/reports/package"):
                if not user:
                    return self._send(302, "", headers={"Location": "/login"})
                if path == "/api/watchlist":
                    return self._json(200, {"watchlist": store.watchlist_list(user["org_id"])})
                if path == "/api/changes":
                    return self._json(200, {"changes": store.changes_for_org(user["org_id"])})
                if path == "/api/reports/package":
                    fmt = query.get("format", "json")
                    start = query.get("start", "0000-01-01")
                    end = query.get("end", "9999-12-31")
                    pkg = evidence.build_package(store, user["org_id"], start, end, now_iso())
                    if fmt == "csv":
                        return self._send(200, evidence.to_csv(pkg), "text/csv")
                    if fmt == "html":
                        return self._send(200, evidence.to_html(pkg))
                    if fmt == "pdf":
                        return self._send(200, evidence.to_pdf(pkg), "application/pdf")
                    return self._json(200, pkg)
                if path == "/dashboard":
                    wl = store.watchlist_list(user["org_id"])
                    changes = store.changes_for_org(user["org_id"], limit=10)
                    org = store.query_one("SELECT * FROM orgs WHERE id=?", (user["org_id"],))
                    rows = "".join(f"<tr><td>{c['vendor_id']}</td><td>{c['classification']}</td><td>{c['detected_at']}</td></tr>" for c in changes)
                    return self._send(200, page("Dashboard",
                        f"<h1>Dashboard — {org['name']}</h1>"
                        f"<p>Plan: <strong>{org['plan']}</strong> · Subscription: {org['subscription_status']} · "
                        f"Watching {len(wl)} vendor(s) (limit {billing.entitlement_limit(store, user['org_id'])})</p>"
                        "<p><a href='/watchlist'>Manage watchlist</a> · <a href='/changes'>Change history</a> · "
                        "<a href='/reports'>Evidence reports</a> · <a href='/settings'>Settings</a></p>"
                        f"<h2>Recent changes on your watchlist</h2><table>{rows or '<tr><td>No changes yet.</td></tr>'}</table>"))
                if path == "/watchlist":
                    vendors = store.list_vendors()
                    watched = {v["id"] for v in store.watchlist_list(user["org_id"])}
                    rows = ""
                    for v in vendors:
                        action = "remove" if v["id"] in watched else "add"
                        label = "Remove" if v["id"] in watched else "Add"
                        rows += (f"<tr><td>{v['name']}</td><td>{'Watching' if v['id'] in watched else '—'}</td>"
                                 f"<td><form method='post' action='/api/watchlist/{action}'>"
                                 f"<input type='hidden' name='vendor_id' value='{v['id']}'>"
                                 f"<button>{label}</button></form></td></tr>")
                    return self._send(200, page("Watchlist", f"<h1>Your watchlist</h1><table>{rows}</table>"))
                if path == "/changes":
                    changes = store.changes_for_org(user["org_id"])
                    rows = "".join(f"<tr><td>{c['detected_at']}</td><td>{c['vendor_id']}</td><td>{c['classification']}</td><td>{c['signals']}</td></tr>" for c in changes)
                    return self._send(200, page("Change history",
                        f"<h1>Change history</h1><table><tr><th>Detected</th><th>Vendor</th><th>Classification</th><th>Signals</th></tr>{rows or '<tr><td colspan=4>No changes recorded for your vendors yet.</td></tr>'}</table>"))
                if path == "/reports":
                    return self._send(200, page("Evidence reports",
                        "<h1>Evidence reports</h1><p>Download a monthly evidence package for your watchlist:</p>"
                        "<ul><li><a href='/api/reports/package?format=json'>JSON</a></li>"
                        "<li><a href='/api/reports/package?format=csv'>CSV</a></li>"
                        "<li><a href='/api/reports/package?format=html'>HTML</a></li>"
                        "<li><a href='/api/reports/package?format=pdf'>PDF</a></li></ul>"
                        f"<p><em>{DISCLAIMER}</em></p>"))
                if path == "/settings":
                    prefs = store.query_one("SELECT * FROM notification_prefs WHERE org_id=?", (user["org_id"],)) or {}
                    return self._send(200, page("Settings",
                        f"<h1>Account settings</h1><p>Signed in as {user['email']}</p>"
                        f"<p>Email alerts: {'on' if prefs.get('email_alerts', 1) else 'off'} · "
                        f"Weekly digest: {'on' if prefs.get('weekly_digest', 1) else 'off'} · "
                        f"Unsubscribed: {'yes' if prefs.get('unsubscribed') else 'no'}</p>"
                        "<form method='post' action='/api/settings'><label><input type='checkbox' name='email_alerts' "
                        f"{'checked' if prefs.get('email_alerts', 1) else ''}> Email alerts</label><br>"
                        "<label><input type='checkbox' name='weekly_digest' "
                        f"{'checked' if prefs.get('weekly_digest', 1) else ''}> Weekly digest</label><br>"
                        "<label>Slack webhook URL <input name='slack_webhook' value=''></label><br>"
                        "<button>Save</button></form>"
                        "<form method='post' action='/api/logout'><button>Log out</button></form>"))
            return self._send(404, page("Not found", "<h1>404</h1><p>Page not found.</p>"))

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/api/stripe/webhook":
                raw = self._body()
                ok, reason = billing.verify_signature(raw, self.headers.get("Stripe-Signature", ""), webhook_secret)
                if not ok:
                    return self._json(400, {"error": f"signature_verification_failed:{reason}"})
                try:
                    event = json.loads(raw.decode("utf-8"))
                except ValueError:
                    return self._json(400, {"error": "invalid_json"})
                status = billing.process_event(store, event, price_map, now_iso())
                return self._json(200, {"received": True, "status": status})
            if path == "/api/monitor/run":
                if not cron_secret or self.headers.get("X-Cron-Secret") != cron_secret:
                    return self._json(401, {"error": "unauthorized"})
                result = run_monitoring(store, evidence_dir)
                delivered = deliver_pending(store, now_iso())
                return self._json(200, {"monitor": result, "notifications": delivered})
            if path == "/api/register":
                form = self._form()
                result = create_org_and_user(store, form.get("org_name", ""), form.get("email", ""), form.get("password", ""))
                if not result["ok"]:
                    return self._send(400, page("Register failed", f"<h1>Could not register</h1><p>{result['error']}</p>"))
                token = create_session(store, result["user_id"])
                return self._send(302, "", headers={
                    "Location": "/dashboard",
                    "Set-Cookie": f"vd_session={token}; HttpOnly; SameSite=Lax; Path=/"})
            if path == "/api/login":
                form = self._form()
                user = authenticate(store, form.get("email", ""), form.get("password", ""))
                if not user:
                    return self._send(401, page("Login failed", "<h1>Login failed</h1><p>Invalid email or password.</p>"))
                token = create_session(store, user["id"])
                return self._send(302, "", headers={
                    "Location": "/dashboard",
                    "Set-Cookie": f"vd_session={token}; HttpOnly; SameSite=Lax; Path=/"})
            user, token = self._user()
            if not user:
                return self._json(401, {"error": "unauthorized"})
            if path == "/api/logout":
                destroy_session(store, token)
                return self._send(302, "", headers={"Location": "/",
                    "Set-Cookie": "vd_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"})
            if path in ("/api/watchlist/add", "/api/watchlist/remove"):
                form = self._form()
                vendor_id = form.get("vendor_id", "")
                if not store.query_one("SELECT id FROM vendors WHERE id=?", (vendor_id,)):
                    return self._json(404, {"error": "vendor_not_found"})
                if path.endswith("/add"):
                    result = store.watchlist_add(user["org_id"], vendor_id, now_iso())
                    if not result["ok"]:
                        return self._json(403, result)
                    return self._send(302, "", headers={"Location": "/watchlist"})
                store.watchlist_remove(user["org_id"], vendor_id)
                return self._send(302, "", headers={"Location": "/watchlist"})
            if path == "/api/settings":
                form = self._form()
                store.execute(
                    "UPDATE notification_prefs SET email_alerts=?, weekly_digest=?, slack_webhook=? WHERE org_id=?",
                    (1 if "email_alerts" in form else 0, 1 if "weekly_digest" in form else 0,
                     form.get("slack_webhook") or None, user["org_id"]))
                return self._send(302, "", headers={"Location": "/settings"})
            if path == "/api/billing/checkout":
                form = self._form()
                result = billing.build_checkout_payload(
                    user["org_id"], form.get("plan", ""), price_map,
                    "https://vendordelta.java1kind.xyz/billing/success",
                    "https://vendordelta.java1kind.xyz/pricing")
                return self._json(200 if result["ok"] else 400, result)
            return self._json(404, {"error": "not_found"})

    return Handler


def serve(store, evidence_dir, host="127.0.0.1", port=8790):
    server = ThreadingHTTPServer((host, port), make_handler(store, evidence_dir, {}))
    print(f"VendorDelta local server on http://{host}:{port} (test mode; console notifications)")
    server.serve_forever()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

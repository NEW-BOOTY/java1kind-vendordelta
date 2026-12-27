# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Live local smoke test: real server + real Stripe TEST price IDs +
signed webhook fixtures. No live mode, no external email. Prints PASS/FAIL lines."""
import http.client
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from vendordelta import billing  # noqa: E402

PORT = 8797
BASE = f"http://127.0.0.1:{PORT}"
SECRET = "whsec_smoke_fixture"
STARTER_PRICE = os.environ.get("SMOKE_STARTER_PRICE", "")
TEAM_PRICE = os.environ.get("SMOKE_TEAM_PRICE", "")

env = dict(os.environ)
env.update({
    "PYTHONPATH": str(ROOT / "engine"),
    "VENDORDELTA_DB": str(ROOT / "data" / "smoke.db"),
    "STRIPE_WEBHOOK_SECRET": SECRET,
    "STRIPE_PRICE_STARTER": STARTER_PRICE,
    "STRIPE_PRICE_TEAM": TEAM_PRICE,
    "CRON_SECRET": "smoke-cron",
    "PORT": str(PORT),
})
for f in (ROOT / "data" / "smoke.db",):
    if f.exists():
        f.unlink()

proc = subprocess.Popen([sys.executable, "-m", "vendordelta.cli", "serve"],
                        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print(f"{'PASS' if condition else 'FAIL'}: {name} {detail}")


def req(method, path, body=None, headers=None, form=False):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=15)
    hdrs = dict(headers or {})
    data = body
    if form and isinstance(body, dict):
        data = urlencode(body)
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    conn.request(method, path, body=data, headers=hdrs)
    resp = conn.getresponse()
    payload = resp.read()
    conn.close()
    return resp.status, dict(resp.getheaders()), payload


try:
    for _ in range(50):
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=2) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(0.2)
    status, _h, body = req("GET", "/health")
    health = json.loads(body)
    check("health endpoint", status == 200 and health["vendors"] == 10, f"vendors={health['vendors']}")
    status, _h, body = req("GET", "/")
    check("landing page", status == 200 and b"VendorDelta" in body)
    status, _h, body = req("GET", "/pricing")
    check("pricing page shows $19/$49", status == 200 and b"$19" in body and b"$49" in body)
    status, headers, _ = req("POST", "/api/register",
                             {"org_name": "Smoke Org", "email": "smoke@example.com",
                              "password": "password-1234"}, form=True)
    check("register -> 302 + HttpOnly cookie", status == 302 and "HttpOnly" in headers.get("Set-Cookie", ""))
    cookie = headers["Set-Cookie"].split(";")[0]
    status, _h, body = req("GET", "/dashboard", headers={"Cookie": cookie})
    check("dashboard shows free plan", status == 200 and b"free" in body)
    status, _h, body = req("POST", "/api/billing/checkout", {"plan": "starter"},
                           headers={"Cookie": cookie}, form=True)
    payload = json.loads(body)
    check("checkout payload uses real test price",
          payload.get("ok") and payload["payload"]["line_items"][0]["price"] == STARTER_PRICE
          and payload["mode"] == "test", f"price={STARTER_PRICE}")
    org_id = payload["payload"]["client_reference_id"]
    checkout_event = {"id": "evt_smoke_checkout", "type": "checkout.session.completed", "livemode": False,
                      "data": {"object": {"customer": "cus_smoke", "client_reference_id": org_id}}}
    raw = json.dumps(checkout_event).encode()
    sig = billing.sign_payload(raw, SECRET, int(time.time()))
    status, _h, body = req("POST", "/api/stripe/webhook", body=raw,
                           headers={"Stripe-Signature": sig, "Content-Type": "application/json"})
    check("checkout webhook processed", status == 200 and json.loads(body)["status"] == "processed")
    sub_event = {"id": "evt_smoke_sub", "type": "customer.subscription.created", "livemode": False,
                 "data": {"object": {"id": "sub_smoke", "customer": "cus_smoke", "status": "active",
                                     "items": {"data": [{"price": {"id": STARTER_PRICE}}]},
                                     "current_period_end": 1794000000}}}
    raw = json.dumps(sub_event).encode()
    sig = billing.sign_payload(raw, SECRET, int(time.time()))
    status, _h, body = req("POST", "/api/stripe/webhook", body=raw,
                           headers={"Stripe-Signature": sig, "Content-Type": "application/json"})
    check("subscription webhook processed", status == 200 and json.loads(body)["status"] == "processed")
    status, _h, body = req("GET", "/dashboard", headers={"Cookie": cookie})
    check("dashboard now starter, limit 25", status == 200 and b"starter" in body and b"25" in body)
    status, _h, body = req("GET", "/api/reports/package?format=pdf", headers={"Cookie": cookie})
    check("evidence PDF downloads", status == 200 and body.startswith(b"%PDF-1.4"))
    status, _h, _ = req("POST", "/api/monitor/run", body=b"{}")
    check("monitor endpoint locked without cron secret", status == 401)
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()

failed = [r for r in results if not r[1]]
print(f"\nSMOKE: {len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

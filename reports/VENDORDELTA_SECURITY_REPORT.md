# VendorDelta — Security Report

Copyright © 2026 Devin B. Royal. All Rights Reserved.

## Threat model coverage (directive Section 7)

| Threat | Control implemented | Verified by |
|---|---|---|
| SSRF (incl. redirect + DNS rebinding) | https-only, embedded-credential rejection, IP-literal and resolved-IP checks for private/loopback/link-local/multicast/reserved, metadata IP/hostname blocklist, per-hop redirect re-validation | 11 URL/fetcher tests |
| Cross-tenant data access | org_id filter on every customer query; watchlist/changes/reports tenant-scoped | Tenant-isolation tests incl. HTTP-level two-org test |
| Account takeover | PBKDF2-HMAC-SHA256 (210k rounds, per-user salt), hashed session tokens, HttpOnly SameSite=Lax cookies, 14-day expiry | Auth tests; raw token never in DB (asserted) |
| Webhook forgery | HMAC-SHA256 over raw body, Stripe t/v1 scheme | Signature tests + HTTP tamper test (400) |
| Replay attacks | 5-minute timestamp tolerance; billing_events PK idempotency | Expired-timestamp test; duplicate returns `duplicate`, processed once |
| Unauthorized report access | Reports require session; package built only from caller's org | Server tests |
| Malicious source content | Content-type allowlist, 5 MB cap, HTML parsed as text (never executed), normalized output encoding in templates | Fetcher tests |
| Scheduler abuse | /api/monitor/run requires CRON_SECRET header (401 without) | Server test + smoke test |
| Repository compromise | Evidence Git history is tamper-evident only — explicitly not the system of record; DB holds hashes independently | Design + pipeline test |
| Dependency compromise | Engine: zero third-party runtime deps. Portal: Astro only | npm audit SKIPPED — audit endpoint errored from this environment; not claimed as passed |
| Notification abuse | Dedupe keys, per-customer prefs, unsubscribe honored before queueing | Notify tests |

## Findings

- **F1 (fixed): Fake-IP proxy DNS vs SSRF check.** The build sandbox resolves
  all public hostnames into 198.18.0.0/15 (RFC 2544) via its egress proxy;
  the first live run failed 10/10 closed (safe failure). Fix: resolved IPs in
  that range are accepted only for hostnames (never IP literals) and only
  when a proxy is actually configured. Residual risk: in a non-proxied
  deployment the range stays blocked; in a proxied deployment the proxy
  performs real resolution. Documented in `security.py`.
- **F2 (accepted, local phase):** Session cookies lack the `Secure` flag
  because the local server is plain HTTP on loopback. Must be set at the
  production port (HTTPS only) — listed in Owner Actions / Phase 7 gate.
- **F3 (accepted):** No rate limiting on auth endpoints in the local server;
  required at the production edge (Cloudflare) before launch — Phase 7 gate.
- **F4:** Privacy/Terms are labeled drafts pending legal review; not binding.
- No critical or high-severity unresolved findings in the local build as
  scoped. This is not an independent security review and does not certify
  production readiness.

# VendorDelta — Deployment Report

Copyright © 2026 Devin B. Royal. All Rights Reserved.

## Status: NOT DEPLOYED (by authorization). Local deployment verified.

## Local deployment (verified)

```bash
bash start.sh   # registry load + server on http://127.0.0.1:8790
```
No Docker required. Docker is optional and intentionally not provided as a
requirement. CI is defined in `.github/workflows/ci.yml` (unittest suite +
Astro build) — CI execution on GitHub is BLOCKED until a repository remote
exists (owner step; no git identity is configured in this environment and
none was invented — 58 files are staged, uncommitted).

## Stripe test-mode objects (created + verified, livemode: false throughout)

| Object | ID | Value |
|---|---|---|
| Product Starter (TEST) | `prod_VWGxOtgP5ebv4D` | — |
| Price Starter | `price_1UVEPKK5IVFDNEg6Z9MvvpaW` | $19/month recurring |
| Product Team (TEST) | `prod_VWGxS0QViwIKiT` | — |
| Price Team | `price_1UVEPLK5IVFDNEg6rzpw0kqS` | $49/month recurring |

No live Stripe objects were created or modified.

## Production deployment plan (Phase 8/9 — requires owner authorization)

1. Cloudflare Pages project for the Astro portal; custom domain
   `vendordelta.java1kind.xyz` (no DNS record exists yet — verified).
2. D1 database from `db/schema.sql` / `store.py` DDL; app tier ported to
   Pages Functions with the same contracts (schema and route contracts are
   the verified local ones).
3. Monitoring engine on a scheduled host (Workers' 10 ms CPU cap excludes
   in-Worker fetch/normalize/PDF) calling the cron-guarded endpoint.
4. Stripe: switch env to live keys + live prices only after owner approval;
   register webhook endpoint; verify signature secret in env (never in repo).
5. Email provider (Resend/Postmark-class) replacing the console adapter;
   verify SPF/DKIM before enabling alerts.
6. Rollback: Pages deployment rollback + D1 time-travel restore; engine is
   stateless apart from the DB and evidence repo (both backed up per runbook).

## Expected operating cost at free tiers

$0 within Cloudflare free limits (Pages 500 builds/mo; D1 5M rows read/day,
100k written/day, 5 GB; Workers 100k req/day for the app tier). First paid
step, if quotas are ever hit, is the $5/mo Workers Paid plan — not authorized.

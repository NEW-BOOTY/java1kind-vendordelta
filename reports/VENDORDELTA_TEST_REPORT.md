# VendorDelta — Test Report

Copyright © 2026 Devin B. Royal. All Rights Reserved.

All results below were executed in-session on 2026-10-27. Nothing is reported
that was not run.

## Automated suite — 58/58 PASS (`python3 -m unittest discover -s tests`)

- `test_security_normalize_classify` (19): SSRF validation incl. DNS
  rebinding and fake-IP proxy cases; normalization noise removal +
  deterministic hashing; classification (no-change, cosmetic, material
  subprocessor add, retention signal, wholesale-replacement review).
- `test_fetcher` (9): OK fetch, 304 handling, redirect-to-private blocked,
  500→retry→success, content-type rejection, oversize rejection, 404,
  robots allowed/disallowed.
- `test_store_auth` (9): registration/login, password hashing, hashed
  sessions, duplicate/invalid rejection, free-plan limit (1), starter limit
  enforcement path, tenant isolation (data + changes), tenant-scoped removal.
- `test_billing_notify_evidence` (12): signature valid/tampered/expired/
  missing; checkout→subscription activates Starter (limit 25); duplicate
  event idempotent; livemode event rejected; payment_failed→past_due;
  subscription deleted→free; checkout payload test-mode only; notification
  dedupe, unsubscribe, console delivery labeling; evidence package in
  JSON/CSV/HTML/PDF with integrity hash and disclaimer.
- `test_pipeline_e2e` (4): full pipeline on fixtures — initial snapshot with
  Git commit, no-change run, material change detected + notification queued
  for the watching tenant only, fetch failure recorded as FETCH_FAILED
  (never faked), duplicate job skipped, health counts.
- `test_server` (5): public pages 200; register→dashboard→watchlist over
  real HTTP; second tenant sees empty watchlist; unauthenticated redirect;
  signed webhook processed / tampered 400 / replay duplicate; monitor
  endpoint 401 without cron secret.

## Live verification (not fixtures)

- **Live monitoring run** against the production registry DB: checked 10,
  ok 10, failed 0, snapshots 10, robots allowed 10/10, evidence rows 10,
  Git evidence repo: 10 commits (HEAD `7ddc803c…`). Initial snapshots carry
  classification REVIEW_REQUIRED (baseline) and created zero customer
  change alerts — correct behavior.
- **Live smoke test** (`scripts/smoke_test.py`): **11/11 PASS** — real server
  + real Stripe test-mode price IDs: register, dashboard free→starter after
  signed webhook lifecycle, limit 25 shown, evidence PDF download, monitor
  endpoint locked.
- **Astro portal build: PASS** — 16 pages, sitemap with 16 URLs, rendered
  output contains no personal name (brand-directive check), footer is
  product-first.
- **Backup/restore drill: PASS** — DB copy reopened, row counts match on
  vendors/documents/snapshots/evidence, `PRAGMA integrity_check` = ok.

## Defects found and fixed during the build

1. Classifier missed retention phrasing "retain data for N days" — pattern widened.
2. Classifier called wholesale document replacement MATERIAL — added
   low-retention REVIEW_REQUIRED rule.
3. Astro sitemap used page-style frontmatter in a `.ts` endpoint — rewritten
   as a GET endpoint; three relative import paths corrected.
4. Server started with an empty registry on a fresh DB — `serve` now loads
   the registry idempotently.
5. SSRF checker vs fake-IP proxy DNS — see Security Report F1.

## Skipped

- npm audit: SKIPPED (audit endpoint errored from this environment).
- JS-rendered vendor documents (e.g., Snowflake): SKIPPED by design in
  Phases 1–4; such vendors are excluded from the verified registry.
- Real email delivery: not applicable — console adapter only, by authorization.

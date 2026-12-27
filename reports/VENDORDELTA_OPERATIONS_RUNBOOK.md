# VendorDelta — Operations Runbook

Copyright © 2026 Devin B. Royal. All Rights Reserved.

## Daily

Preferred (Phase 5 scheduler — runs every due job, records state, detects
missed schedules, refuses overlap):

```bash
export PYTHONPATH="$PWD/engine"
python3 -m vendordelta.cli scheduler          # one tick: monitor/retries/digest/evidence/healthcheck as due
python3 -m vendordelta.cli scheduler-status   # per-job state + unacknowledged alerts
python3 -m vendordelta.cli metrics            # latest coverage/failure/queue metrics
python3 -m vendordelta.cli alerts             # ops alerts incl. dead letters and missed runs
python3 -m vendordelta.cli backup             # timestamped DB + evidence bundle (keeps newest 7)
```

Manual equivalents:

```bash
python3 -m vendordelta.cli load-registry   # idempotent upsert
python3 -m vendordelta.cli monitor         # idempotent per hourly bucket
python3 -m vendordelta.cli process-retries # due fetch retries (backoff/dead-letter handled inside)
python3 -m vendordelta.cli health          # coverage: ok/failed/never-checked
```

Failed fetches retry automatically (2^attempts minutes, cap 6h, max 5
attempts, then dead-letter + alert). Restore:
`python3 -m vendordelta.cli restore data/backups/<backup-dir>` — hashes and
row counts are verified before anything is overwritten.
A successful scheduler invocation is not proof of coverage — always read
`health`: `documents_failed` and `documents_never_checked` must be explained.
Failed fetches are recorded per document in `documents.last_status` and as
FETCH_FAILED evidence rows. Robots-disallowed sources are never fetched;
their status is visible on the vendor record.

## Weekly

```bash
python3 -m vendordelta.cli digest          # queues + console-delivers digests
```
Review: failing vendor sources (health), notification failures
(`notifications` where status='failed'), free-tier quota headroom (Phase 8).

## Monthly

Generate evidence packages per org (`/api/reports/package?format=pdf|csv|json|html`
or `python3 -m vendordelta.cli report <org_id>`), reconcile subscriptions
(`subscriptions` vs Stripe dashboard, test mode locally), review
`billing_events` for unprocessed types.

## Failure recovery

- Crashed monitor run: the next run marks stale `running` jobs `interrupted`
  and proceeds; completed hourly buckets are never re-run.
- Notification failures: rows stay `failed` with `last_error` and attempts;
  delivery retries on the next `deliver_pending` until 3 attempts.
- Stripe webhook retries/duplicates: safe — event IDs are primary keys.

## Backup and restore

- Backup: copy `data/vendordelta.db` and the `data/evidence/` Git repo.
- Restore drill (verified 2026-10-27): reopening the copied DB returns
  matching row counts and `PRAGMA integrity_check` = ok.
- Evidence integrity: recompute SHA-256 of any normalized snapshot and
  compare against `evidence.current_hash` and the Git manifest entry.

## Secrets

All secrets come from environment variables (see `.env.example`). Never
commit `.env`. Webhook secrets, cron secret, and Stripe keys are never
logged by the application.

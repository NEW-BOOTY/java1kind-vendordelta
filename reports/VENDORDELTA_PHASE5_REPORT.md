# VendorDelta — Phase 5 Report (Automation & Reliability)

Copyright © 2026 Devin B. Royal. All Rights Reserved.

Authorized by Devin in-chat 2026-10-27 ("go ahead" on the Phase 5
recommendation). Scope held: local only — no deployment, no DNS, no live
Stripe, no external email (notifications remain console-gated).

## Implemented

- **Scheduler** (`engine/vendordelta/scheduler.py`): persistent job state
  (monitor hourly, retries 15 min, digest weekly, evidence monthly,
  healthcheck daily); single-row lock with heartbeat; stale-lock takeover
  with ops alert; missed-schedule detection (missed_count + alert + catch-up
  run, never silently dropped); a failing job records `job_failed` and does
  not kill the scheduler.
- **Retry queue + dead letters** (`ops.py`): failed fetches queue
  automatically from the monitoring run; exponential backoff
  (2^attempts minutes, cap 6h); success dequeues; after 5 attempts the entry
  moves to `dead_letters` with an ops alert and a metric. Nothing fails
  silently.
- **Metrics** (`ops.py`, `/api/ops`, CLI `metrics`): coverage, failures,
  material changes, retry depth, health — recorded per run and queryable.
- **Health** (`monitor.health`): now includes coverage % (ok + not_modified),
  retry depth, dead letters, unacknowledged alerts. `/api/ops` is
  cron-secret gated (401 without, 200 with — verified live).
- **Automated backup/restore** (`backup.py`, CLI `backup`/`restore`):
  consistent SQLite copy + evidence-repo `git bundle` + hash manifest;
  restore verifies hashes and row counts BEFORE restoring and refuses
  corrupt backups; retention pruning keeps the newest 7.
- **Monitor refactor**: per-document processing extracted
  (`process_document`) so the scheduler, CLI, and retry queue share identical
  semantics.

## Tests — 73/73 PASS (58 regression + 13 Phase 5, +2 regression tests below)

Phase 5 tests cover: retry recovery after vendor outage, dead-letter after
max attempts with alert, idempotent enqueue, not-due retries untouched,
first-tick runs all jobs, not-due skipping, missed-schedule catch-up, lock
overlap + stale takeover, repeated runs without duplicate changes, metrics
recorded, backup/verify/restore roundtrip, corrupt backup refused, prune
retention.

## Live verification (real registry, real network)

- Scheduler tick 1 (2026-10-27T18:10Z): all 5 jobs completed. Monitor:
  checked 10, ok 8, not_modified 2, failed 0. Scheduler tick 2 minutes
  later: every job correctly `not_due`.
- Backup created: `data/backups/backup-2026-10-27T18120` (DB SHA-256
  86a61b09…, evidence bundle 0feed946…, row counts vendors 10 / snapshots 12
  / evidence 12). Restored to a clean directory and verified: counts match,
  evidence Git history restored (12 commits), health coverage 100.0%.

## Defect found live — and fixed, with the record kept

The second live run classified an **Atlassian** change as MATERIAL_CHANGE.
Inspection of the stored diff showed the changed lines were
**navigation-menu labels** (Atlassian serves menu variants; menu markup in
non-semantic divs leaked past the normalizer, and a short heading fragment
matched the subprocessor pattern). No customer was notified — no org watches
Atlassian in the local DB — and the change record is retained as evidence,
annotated by ops alert `false_positive_review`.

Fixes, each with regression tests:
1. Normalizer drop-hints extended (menu, nav, header, footer, dropdown,
   mega, breadcrumb, sidebar, promo, toolbar, site-head).
2. Classifier fragment guard: a MATERIAL call now requires a substantive
   (sentence-like) changed line carrying the signal; fragment-only changes
   classify REVIEW_REQUIRED instead.
3. Health coverage metric counted `not_modified` documents as uncovered
   (showed 80% after a fully successful run) — corrected to 100%.

## Acceptance (directive Phase 5)

| Gate | Result |
|---|---|
| Schedulers implemented with persistent state | PASS |
| Retry system with backoff + dead-letter handling | PASS |
| Health checks + monitoring metrics | PASS |
| Failure recovery (stale jobs, stale locks, vendor outage, corrupt backup) | PASS |
| Backup and restore procedures, drill executed | PASS |
| Repeated scheduled runs complete without duplicates | PASS (fixture cycles + two live ticks) |

Phase 5 status: **PASS (local)**. The product's overall status remains
IMPLEMENTED — VERIFICATION INCOMPLETE for production: Phases 6–9 are not
executed, nothing is deployed, email remains console-only.

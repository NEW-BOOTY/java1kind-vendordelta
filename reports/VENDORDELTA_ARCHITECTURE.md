# VendorDelta — Architecture Report

Copyright © 2026 Devin B. Royal. All Rights Reserved.

## Implemented architecture (Phases 1–4, local)

Two deployable halves with one shared data contract:

1. **Monitoring engine + application server** — Python 3 stdlib only, zero
   third-party runtime dependencies (`engine/vendordelta/`).
   - `security.py` — SSRF/URL validation (scheme, credentials, IP-literal and
     DNS-resolution checks, metadata endpoints, redirect re-validation).
   - `fetcher.py` — conditional requests (ETag/Last-Modified), bounded retries
     with backoff, content-type allowlist, 5 MB cap, robots.txt check.
   - `normalize.py` — deterministic HTML noise removal + SHA-256 hashing
     (normalization version `norm-1.0`).
   - `classify.py` — deterministic diff + materiality rules
     (NO_CHANGE / COSMETIC / POTENTIAL_MATERIAL / MATERIAL / REVIEW_REQUIRED;
     FETCH_FAILED recorded by the pipeline).
   - `monitor.py` — idempotent scheduled pipeline, Git evidence snapshots,
     watchlist matching, notification queueing, health/coverage stats.
   - `store.py` — SQLite store, D1-portable SQL (DDL in-module + `db/schema.sql`).
   - `auth.py` — PBKDF2 passwords, SHA-256-hashed session tokens.
   - `billing.py` — Stripe webhook HMAC verification on raw body, replay
     tolerance, idempotent event processing, entitlement enforcement,
     live-mode hard refusal.
   - `notify.py` — console adapter only; dedupe keys; bounded retries;
     delivery state labeled `delivered_console`, never "sent".
   - `evidence.py` — monthly evidence packages in JSON/CSV/HTML/PDF with a
     package-level integrity hash and the non-certification disclaimer.
   - `server.py` — customer application (16 routes: landing, pricing,
     register, login, dashboard, directory, watchlist, changes, reports,
     settings, privacy, terms, support, health, webhook, cron-guarded monitor).
2. **Public portal** — Astro static site (`src/`): landing, pricing, support,
   privacy/terms drafts, vendor directory + 10 vendor intelligence pages,
   generated sitemap (16 URLs). Builds clean; renders product-first branding
   per the Master SaaS & B2B Brand Identity Directive v1.0.

## Data model

15 tables: vendors, documents, snapshots, evidence, changes, orgs, users,
sessions, watchlist, notification_prefs, notifications, billing_events,
subscriptions, jobs, audit_log. Every customer-scoped query filters by
`org_id`; there is no unscoped read path for watchlists, changes, or reports.

## Synergy gates (directive Section 9)

- S1 Independent operation: **PASS** — no JAVA1KIND service is called.
- S2 Integration contracts documented: **PASS as documentation** — evidence
  packages are versioned JSON with integrity hashes; no adapters built
  (per directive: inspect real interfaces before building; none were
  inspected in Phases 1–4, so none were faked).
- S3 Unavailable integrations cannot break core monitoring: **PASS** (none wired).
- S4 Cross-platform auth boundaries: N/A until an integration is authorized.
- S5 Portable evidence export: **PASS** — JSON/CSV/HTML/PDF.
- S6/S7: not evaluated; require an authorized integration phase.

## Production port (Phase 8, owner-gated)

Astro portal → Cloudflare Pages; schema → D1; engine → scheduled Worker/cron
host or external runner (Workers' 10 ms CPU cap makes in-Worker fetching and
PDF generation impractical — verified constraint from Phase 0); Stripe test
prices already exist (see Deployment Report).

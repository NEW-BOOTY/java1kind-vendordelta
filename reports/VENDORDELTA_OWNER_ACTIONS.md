# VendorDelta — Owner Actions

Copyright © 2026 Devin B. Royal. All Rights Reserved.

Nothing below was done for you — each item needs your explicit decision.

## To unlock Phase 5+ / staging

1. **Git identity + GitHub repo** — set your git name/email and create the
   remote; the tree is staged (58 files) and CI will run on first push.
2. **Phase 5 authorization** — automation/reliability phase (schedulers at
   scale, retry/dead-letter hardening, backup automation) when you want it.
3. **Email provider account** — Resend/Postmark-class account + sending
   domain; until then notifications remain console-only and nothing is sent.

## To unlock production (Phase 8/9)

4. **DNS + deployment approval** — create the Cloudflare Pages project and
   the `vendordelta.java1kind.xyz` record (none exists today).
5. **Stripe live mode** — live keys via the secure flow, live prices,
   Customer Portal configuration in the Stripe Dashboard (also closes the
   one PARTIAL item in the readiness matrix), webhook endpoint registration.
   Tax handling decision is yours.
6. **Legal review** — privacy/terms drafts are labeled and unpublished as
   binding terms until reviewed.
7. **Rate limiting + Secure cookies** — confirm Cloudflare edge rules at
   deploy time (Phase 7 gates F2/F3 in the Security Report).

## Decisions worth your attention (not blockers)

- Microsoft/Airtable registry entries are the weakest verifications of the
  ten (see Release Readiness) — keep, replace, or accept as labeled.
- Customer validation interviews have not been run; $19/$49 pricing is
  unvalidated. Recommend interviews before Phase 9 spend.
- Actual revenue: $0. Customers: 0. This build changed neither, by design.

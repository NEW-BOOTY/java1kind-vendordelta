# VendorDelta — Pricing & Customer Onboarding

Copyright © 2026 Devin B. Royal. All Rights Reserved.

## Pricing

Free $0 — 1 vendor, weekly digest. Starter $19/mo — 25 vendors, email
alerts, weekly digest, basic change history. Team $49/mo — 100 vendors,
email alerts, weekly digest, Slack notifications, monthly evidence PDF,
extended change history. Annual (~10× monthly) is subject to owner approval
and not yet sold. Test-mode Stripe prices exist for Starter and Team (see
Deployment Report); live billing is disabled.

## Onboarding (as implemented)

1. Register an organization (email + password ≥ 10 chars).
2. You start on Free (1 vendor). Open the watchlist, add vendors from the
   verified directory — limits are enforced server-side with a clear
   `plan_limit_reached` response.
3. Choose a plan on the pricing page; Checkout (test mode) provisions via
   Stripe, and your entitlements update only when Stripe's signed webhook
   confirms the subscription — never from the success redirect.
4. Configure notification preferences and (Team) a Slack webhook in Settings.
5. Material changes alert you; the monthly evidence package is under Reports
   in JSON, CSV, HTML, or PDF.

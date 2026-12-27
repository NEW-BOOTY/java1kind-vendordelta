# VendorDelta API (local application server)

Copyright © 2026 Devin B. Royal. All Rights Reserved.

Public: `GET /` landing · `GET /pricing` · `GET /vendors` · `GET /api/vendors`
(registry + documents) · `GET /health` (coverage stats) · `GET /privacy` ·
`GET /terms` · `GET /support`.

Authenticated (session cookie `vd_session`, HttpOnly):
`GET /dashboard` · `GET /watchlist` · `POST /api/watchlist/add|remove`
(form field `vendor_id`; plan limit enforced server-side, 403 with
`plan_limit_reached`) · `GET /api/watchlist` · `GET /api/changes` ·
`GET /changes` · `GET /reports` · `GET /api/reports/package?format=json|csv|html|pdf&start=&end=`
· `GET|POST /settings` + `POST /api/settings` · `POST /api/logout` ·
`POST /api/billing/checkout` (form field `plan`; returns the test-mode
Checkout payload contract — entitlements change only via verified webhooks).

Machine: `POST /api/stripe/webhook` (raw body, `Stripe-Signature` header;
400 on verification failure; duplicate event IDs acknowledged as
`duplicate`) · `POST /api/monitor/run` (header `X-Cron-Secret`; 401 without).

Auth: `POST /api/register` (org_name, email, password ≥10) ·
`POST /api/login`.

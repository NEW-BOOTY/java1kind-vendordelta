# VendorDelta

Created by Devin B. Royal

Copyright © 2026 Devin B. Royal. All Rights Reserved.

## Proprietary source snapshot

This repository contains proprietary JAVA1KIND™ source code created by Devin B. Royal. Publication of this source does not grant a licence to use, copy, modify, distribute, or create derivative works, except where a separate licence file in this repository expressly grants those rights.

Repository visibility at publication: **public**.

### Included source components

- `.` — source component `vendordelta` (73 files)

Runtime state, credentials, private keys, environment files, dependency directories, databases, logs, backups, and generated build caches were excluded from this snapshot.

---

## Project README

# VendorDelta™ by JAVA1KIND™

Vendor compliance change monitoring: monitors public subprocessor, privacy,
and DPA documents, detects meaningful changes, maintains SHA-256 evidence
history, notifies customers, and generates monthly compliance evidence
packages. **Local engineering build (Phases 1–4). Not deployed. Stripe is
test-mode only. Email is console-mode only (sends nothing).**

## Run it (no Docker required — Docker is optional and not provided)

```bash
bash start.sh          # loads the verified vendor registry, serves on :8790
```

Or step by step:

```bash
export PYTHONPATH="$PWD/engine"
python3 -m vendordelta.cli load-registry
python3 -m vendordelta.cli monitor     # one monitoring run (live vendor fetches)
python3 -m vendordelta.cli health
python3 -m vendordelta.cli serve       # dashboard at http://127.0.0.1:8790
```

## Test

```bash
export PYTHONPATH="$PWD/engine"
python3 -m unittest discover -s tests -v
cd . && npm install && npm run build   # Astro public portal
```

## Layout

- `engine/vendordelta/` — monitoring engine + application server (Python stdlib only)
- `data/vendors.json` — verified vendor registry (10 vendors, live-verified 2026-10-27)
- `db/schema.sql` — D1/SQLite schema notes (executable DDL lives in `store.py`)
- `src/` — Astro public portal (landing, pricing, vendor intelligence pages, sitemap)
- `tests/` — unit, integration, security, and end-to-end tests on fixtures
- `docs/` — architecture, security, deployment, operations, commercialization
- `reports/` — phase test/deployment/release reports

Pricing: Free (1 vendor) · Starter $19/mo (25 vendors) · Team $49/mo (100 vendors).

VendorDelta provides monitoring evidence only. It does not certify SOC 2,
ISO 27001, GDPR, or any other compliance status.

Copyright © 2026 Devin B. Royal. All Rights Reserved.

---

Created by Devin B. Royal

Copyright © 2026 Devin B. Royal. All Rights Reserved.

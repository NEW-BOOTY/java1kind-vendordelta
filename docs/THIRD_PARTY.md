# Third-party inventory (SBOM summary)

Copyright © 2026 Devin B. Royal. All Rights Reserved.

- Engine/application: **Python 3 standard library only** — no third-party
  runtime dependencies, no third-party licenses to preserve in the engine.
- Public portal: Astro 4 (MIT) and its transitive build dependencies as
  locked in `package-lock.json` (build-time only; the shipped static output
  contains no third-party runtime code beyond Astro's static generation).
- Services (no code copied): Stripe API (test mode), Cloudflare
  (target platform, not yet deployed).
- Vendor documents monitored are public web documents; VendorDelta stores
  normalized text snapshots in a private evidence store, and public pages
  carry only factual metadata, hashes, and source links.

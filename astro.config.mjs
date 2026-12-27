// Copyright © 2026 Devin B. Royal. All Rights Reserved.
import { defineConfig } from 'astro/config';

// Static public portal (landing, pricing, vendor intelligence pages).
// The authenticated application is served by the VendorDelta app server in
// Phases 1-4 and ports to Cloudflare Pages Functions + D1 at Phase 8/9
// using db/schema.sql — see docs/DEPLOYMENT.md.
export default defineConfig({
  site: 'https://vendordelta.quotiesai.com',
  output: 'static',
});
// Copyright © 2026 Devin B. Royal. All Rights Reserved.

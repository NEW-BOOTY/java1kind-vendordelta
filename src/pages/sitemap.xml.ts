// Copyright © 2026 Devin B. Royal. All Rights Reserved.
import registry from '../../data/vendors.json';

export function GET() {
  const base = 'https://vendordelta.quotiesai.com';
  const paths = ['', '/pricing', '/vendors', '/status', '/demo', '/privacy', '/terms', '/support',
    ...registry.vendors.map((v) => `/vendors/${v.id}`)];
  const body = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${paths.map((p) => `<url><loc>${base}${p}</loc></url>`).join('\n')}\n</urlset>\n`;
  return new Response(body, { headers: { 'Content-Type': 'application/xml' } });
}
// Copyright © 2026 Devin B. Royal. All Rights Reserved.

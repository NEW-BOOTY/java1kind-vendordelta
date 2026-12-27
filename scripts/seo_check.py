# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Technical SEO checks over the built portal (dist/).

Fails (exit 1) if any page lacks a title, meta description, or canonical;
if JSON-LD does not parse; if titles duplicate; if the sitemap misses a
built page or lists a missing one; if robots.txt is absent; or if a
personal name appears in rendered output (Master Brand Directive).
"""
import json
import re
import sys
from pathlib import Path

DIST = Path(__file__).resolve().parents[1] / "dist"
SITE = "https://vendordelta.java1kind.xyz"


def main():
    errors = []
    pages = sorted(DIST.rglob("*.html"))
    if not pages:
        print("FAIL: no built pages found in dist/ — run npm run build first")
        return 1
    titles = {}
    built_paths = set()
    for page in pages:
        html = page.read_text(encoding="utf-8")
        rel = "/" + str(page.relative_to(DIST)).replace("index.html", "").rstrip("/")
        built_paths.add(rel or "/")
        title = re.search(r"<title>(.*?)</title>", html, re.S)
        if not title or not title.group(1).strip():
            errors.append(f"{rel}: missing title")
        else:
            titles.setdefault(title.group(1).strip(), []).append(rel)
        if 'name="description"' not in html:
            errors.append(f"{rel}: missing meta description")
        if 'rel="canonical"' not in html:
            errors.append(f"{rel}: missing canonical")
        if "Devin B. Royal" in html or "Devin Benard" in html:
            errors.append(f"{rel}: personal name in rendered output")
        for block in re.findall(r'application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
            try:
                json.loads(block)
            except ValueError:
                errors.append(f"{rel}: JSON-LD does not parse")
        if "cloudflareinsights" in html:
            errors.append(f"{rel}: analytics beacon present but token was not configured for this check")
    for title, where in titles.items():
        if len(where) > 1:
            errors.append(f"duplicate title {title!r} on {where}")
    sitemap = DIST / "sitemap.xml"
    if not sitemap.exists():
        errors.append("sitemap.xml missing")
    else:
        listed = {u.replace(SITE, "") or "/"
                  for u in re.findall(r"<loc>(.*?)</loc>", sitemap.read_text())}
        for path in built_paths:
            if path not in listed:
                errors.append(f"sitemap missing built page {path}")
        for path in listed:
            if path not in built_paths:
                errors.append(f"sitemap lists unbuilt page {path}")
    if not (DIST / "robots.txt").exists():
        errors.append("robots.txt missing from dist/")
    if errors:
        print(f"SEO CHECK: FAIL ({len(errors)} problem(s))")
        for e in errors:
            print(" -", e)
        return 1
    print(f"SEO CHECK: PASS ({len(pages)} pages, {len(titles)} unique titles, sitemap complete)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

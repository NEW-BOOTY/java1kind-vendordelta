# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Resilient, SSRF-safe public-document fetcher (Module B).

- ETag / Last-Modified conditional requests
- Exponential-backoff retries for transient failures
- Redirects re-validated against SSRF rules on every hop
- Content-type allowlist, max response size, timeout
- robots.txt checked and recorded; disallowed paths are never fetched
Transport is injectable so tests run deterministically on fixtures.
"""
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urljoin, urlparse

from .security import validate_url

USER_AGENT = "VendorDelta/1.0 (+https://java1kind.xyz/vendordelta; compliance change monitoring)"
MAX_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = ("text/html", "text/plain", "application/pdf", "application/xhtml+xml")
TIMEOUT_SECONDS = 25
MAX_REDIRECTS = 5


class FetchResult:
    def __init__(self, status, http_status=None, body=b"", content_type="", etag=None,
                 last_modified=None, error=None, not_modified=False, final_url=None):
        self.status = status  # ok | not_modified | failed
        self.http_status = http_status
        self.body = body
        self.content_type = content_type
        self.etag = etag
        self.last_modified = last_modified
        self.error = error
        self.not_modified = not_modified
        self.final_url = final_url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_transport(url, headers):
    req = urllib.request.Request(url, headers=headers, method="GET")
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
            return resp.status, dict(resp.headers), resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read(MAX_BYTES + 1) if e.fp else b""


def check_robots(url, transport=None):
    """Return 'allowed' | 'disallowed' | 'unknown' (fetch robots.txt once)."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    transport = transport or _default_transport
    try:
        status, _headers, body = transport(robots_url, {"User-Agent": USER_AGENT})
        if status != 200:
            return "unknown"
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(body.decode("utf-8", errors="replace").splitlines())
        return "allowed" if rp.can_fetch(USER_AGENT, url) else "disallowed"
    except Exception:
        return "unknown"


def fetch(url, etag=None, last_modified=None, transport=None, retries=3,
          sleeper=time.sleep, allow_http=False):
    transport = transport or _default_transport
    ok, reason = validate_url(url, allow_http=allow_http)
    if not ok:
        return FetchResult("failed", error=f"url_rejected:{reason}")
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,text/plain,application/pdf"}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        attempt = 0
        while True:
            try:
                status, resp_headers, body = transport(current, headers)
                break
            except Exception as exc:  # network error -> retry with backoff
                attempt += 1
                if attempt > retries:
                    return FetchResult("failed", error=f"network_error:{type(exc).__name__}")
                sleeper(min(2 ** attempt, 8))
        if status in (301, 302, 303, 307, 308):
            location = resp_headers.get("Location") or resp_headers.get("location")
            if not location:
                return FetchResult("failed", http_status=status, error="redirect_without_location")
            current = urljoin(current, location)
            ok, reason = validate_url(current, allow_http=allow_http)
            if not ok:
                return FetchResult("failed", http_status=status, error=f"redirect_rejected:{reason}")
            continue
        if status == 304:
            return FetchResult("not_modified", http_status=304, not_modified=True, final_url=current)
        if status == 429 or status >= 500:
            retry = 0
            while (status == 429 or status >= 500) and retry < retries:
                retry += 1
                sleeper(min(2 ** retry, 8))
                try:
                    status, resp_headers, body = transport(current, headers)
                except Exception as exc:
                    return FetchResult("failed", http_status=status,
                                       error=f"network_error_on_retry:{type(exc).__name__}")
            if status == 429 or status >= 500:
                return FetchResult("failed", http_status=status, error=f"http_{status}_after_retries")
        if status != 200:
            return FetchResult("failed", http_status=status, error=f"http_{status}")
        content_type = (resp_headers.get("Content-Type") or resp_headers.get("content-type") or "").split(";")[0].strip()
        if content_type and content_type not in ALLOWED_TYPES:
            return FetchResult("failed", http_status=status, error=f"content_type_rejected:{content_type}")
        if len(body) > MAX_BYTES:
            return FetchResult("failed", http_status=status, error="response_too_large")
        return FetchResult(
            "ok", http_status=status, body=body, content_type=content_type or "text/html",
            etag=resp_headers.get("ETag") or resp_headers.get("etag"),
            last_modified=resp_headers.get("Last-Modified") or resp_headers.get("last-modified"),
            final_url=current)
    return FetchResult("failed", error="too_many_redirects")
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

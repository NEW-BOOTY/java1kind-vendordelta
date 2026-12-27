# Copyright © 2026 Devin B. Royal. All Rights Reserved.
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from vendordelta import fetcher  # noqa: E402
from vendordelta.security import validate_url  # noqa: E402

# Patch DNS validation for fixture hosts: example.test resolves publicly.
fetcher.validate_url = lambda url, allow_http=False: validate_url(  # noqa: E731
    url, allow_http=allow_http, resolver=lambda host: ["93.184.216.34"])


def transport_factory(responses):
    calls = {"n": 0}

    def transport(url, headers):
        calls["n"] += 1
        key = url
        if key not in responses:
            return 404, {}, b"not found"
        item = responses[key]
        if isinstance(item, list):
            return item.pop(0) if len(item) > 1 else item[0]
        return item

    transport.calls = calls
    return transport


class TestFetcher(unittest.TestCase):
    URL = "https://vendors.example.test/subprocessors"

    def test_ok_fetch(self):
        t = transport_factory({self.URL: (200, {"Content-Type": "text/html", "ETag": '"v1"'}, b"<p>hi</p>")})
        result = fetcher.fetch(self.URL, transport=t, sleeper=lambda s: None)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.etag, '"v1"')

    def test_not_modified(self):
        t = transport_factory({self.URL: (304, {}, b"")})
        result = fetcher.fetch(self.URL, etag='"v1"', transport=t, sleeper=lambda s: None)
        self.assertEqual(result.status, "not_modified")

    def test_redirect_to_private_blocked(self):
        t = transport_factory({self.URL: (302, {"Location": "https://127.0.0.1/secret"}, b"")})
        result = fetcher.fetch(self.URL, transport=t, sleeper=lambda s: None)
        self.assertEqual(result.status, "failed")
        self.assertIn("redirect_rejected", result.error)

    def test_retry_then_success(self):
        t = transport_factory({self.URL: [(500, {}, b"err"), (200, {"Content-Type": "text/html"}, b"ok")]})
        result = fetcher.fetch(self.URL, transport=t, sleeper=lambda s: None)
        self.assertEqual(result.status, "ok")
        self.assertEqual(t.calls["n"], 2)

    def test_content_type_rejected(self):
        t = transport_factory({self.URL: (200, {"Content-Type": "application/octet-stream"}, b"MZ")})
        result = fetcher.fetch(self.URL, transport=t, sleeper=lambda s: None)
        self.assertEqual(result.status, "failed")
        self.assertIn("content_type_rejected", result.error)

    def test_oversize_rejected(self):
        big = b"x" * (fetcher.MAX_BYTES + 10)
        t = transport_factory({self.URL: (200, {"Content-Type": "text/html"}, big)})
        result = fetcher.fetch(self.URL, transport=t, sleeper=lambda s: None)
        self.assertEqual(result.status, "failed")
        self.assertIn("too_large", result.error)

    def test_http_404_failed(self):
        t = transport_factory({})
        result = fetcher.fetch(self.URL, transport=t, sleeper=lambda s: None)
        self.assertEqual(result.status, "failed")

    def test_robots_disallowed(self):
        t = transport_factory({"https://vendors.example.test/robots.txt":
                               (200, {}, b"User-agent: *\nDisallow: /subprocessors\n")})
        self.assertEqual(fetcher.check_robots(self.URL, transport=t), "disallowed")

    def test_robots_allowed(self):
        t = transport_factory({"https://vendors.example.test/robots.txt":
                               (200, {}, b"User-agent: *\nAllow: /\n")})
        self.assertEqual(fetcher.check_robots(self.URL, transport=t), "allowed")


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

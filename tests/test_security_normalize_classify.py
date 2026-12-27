# Copyright © 2026 Devin B. Royal. All Rights Reserved.
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from vendordelta.classify import classify_change  # noqa: E402
from vendordelta.normalize import content_hash, normalize_html, normalize_text  # noqa: E402
from vendordelta.security import validate_url  # noqa: E402

PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731
PRIVATE = lambda host: ["10.0.0.5"]  # noqa: E731


class TestURLValidation(unittest.TestCase):
    def test_public_https_ok(self):
        ok, _ = validate_url("https://example.com/legal", resolver=PUBLIC)
        self.assertTrue(ok)

    def test_loopback_blocked(self):
        ok, reason = validate_url("https://127.0.0.1/admin", resolver=PUBLIC)
        self.assertFalse(ok)

    def test_private_ip_literal_blocked(self):
        ok, _ = validate_url("https://192.168.1.10/x", resolver=PUBLIC)
        self.assertFalse(ok)

    def test_metadata_ip_blocked(self):
        ok, _ = validate_url("https://169.254.169.254/latest/meta-data", resolver=PUBLIC)
        self.assertFalse(ok)

    def test_localhost_blocked(self):
        ok, _ = validate_url("https://localhost:8790/", resolver=PUBLIC)
        self.assertFalse(ok)

    def test_dns_rebinding_blocked(self):
        ok, reason = validate_url("https://innocent.example.com/page", resolver=PRIVATE)
        self.assertFalse(ok)
        self.assertIn("non_public_ip", reason)

    def test_http_rejected_by_default(self):
        ok, _ = validate_url("http://example.com/page", resolver=PUBLIC)
        self.assertFalse(ok)

    def test_embedded_credentials_rejected(self):
        ok, _ = validate_url("https://user:pass@example.com/page", resolver=PUBLIC)
        self.assertFalse(ok)

    def test_benchmark_range_literal_still_blocked(self):
        ok, _ = validate_url("https://198.18.0.10/x", resolver=PUBLIC)
        self.assertFalse(ok)

    def test_benchmark_fake_ip_proxy_resolution(self):
        import os
        resolver = lambda host: ["198.18.18.80"]  # noqa: E731
        with unittest.mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy:3128"}):
            ok, _ = validate_url("https://example.com/page", resolver=resolver)
            self.assertTrue(ok)
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HTTPS_PROXY", None)
            os.environ.pop("https_proxy", None)
            ok, _ = validate_url("https://example.com/page", resolver=resolver)
            self.assertFalse(ok)

    def test_non_http_scheme_rejected(self):
        ok, _ = validate_url("file:///etc/passwd", resolver=PUBLIC)
        self.assertFalse(ok)


class TestNormalize(unittest.TestCase):
    HTML = """<html><head><style>x{}</style><script>track()</script></head>
    <body><nav>Menu Home</nav><div class="cookie-banner">We use cookies</div>
    <h1>Privacy Policy</h1><p>We retain personal data for 30 days after closure.</p>
    <footer>Copyright footer noise</footer></body></html>"""

    def test_noise_removed_legal_text_kept(self):
        out = normalize_html(self.HTML)
        self.assertIn("We retain personal data for 30 days after closure.", out)
        self.assertIn("Privacy Policy", out)
        self.assertNotIn("track()", out)
        self.assertNotIn("We use cookies", out)
        self.assertNotIn("Menu Home", out)
        self.assertNotIn("footer noise", out)

    def test_deterministic_hash(self):
        a = normalize_html(self.HTML)
        b = normalize_html(self.HTML)
        self.assertEqual(a, b)
        self.assertEqual(content_hash(a), content_hash(b))
        self.assertEqual(len(content_hash(a)), 64)

    def test_tracking_params_stripped(self):
        out = normalize_text("See terms?utm_source=ad&sessionid=abc123 for details")
        self.assertNotIn("utm_source", out)
        self.assertIn("See terms", out)


class TestClassify(unittest.TestCase):
    BASE = "Sub-processors\nAcme Hosting processes data in the EU.\nWe retain data for 30 days.\n"

    def test_no_change(self):
        self.assertEqual(classify_change(self.BASE, self.BASE)["classification"], "NO_CHANGE")

    def test_cosmetic_only(self):
        changed = self.BASE.replace("Sub-processors", "Sub-processors!")
        self.assertEqual(classify_change(self.BASE, changed)["classification"], "COSMETIC_CHANGE")

    def test_material_subprocessor_added(self):
        changed = self.BASE + "NewCorp Analytics is a sub-processor processing data in the US.\n"
        result = classify_change(self.BASE, changed)
        self.assertEqual(result["classification"], "MATERIAL_CHANGE")
        self.assertIn("subprocessor_change", result["signals"])

    def test_potential_retention_change(self):
        changed = self.BASE.replace("retain data for 30 days", "retain data for 90 days")
        result = classify_change(self.BASE, changed)
        self.assertIn(result["classification"], ("POTENTIAL_MATERIAL_CHANGE", "MATERIAL_CHANGE"))
        self.assertIn("retention_change", result["signals"])

    def test_nav_fragment_change_is_not_material(self):
        # Regression: live Atlassian menu variant (2026-10-27) produced many
        # short nav-label changes and was misclassified MATERIAL_CHANGE.
        old = self.BASE + "Products\nDevelopers\nFeatured apps\nSee all apps\nSub-processors\n"
        new = self.BASE + "FEATURED APPS\nSolutions\nCollections\nView apps\nSubprocessors\n"
        result = classify_change(old, new)
        self.assertEqual(result["classification"], "REVIEW_REQUIRED")
        self.assertIn("fragment_only_change", result["signals"])

    def test_menu_class_markup_dropped_by_normalizer(self):
        html = ("<html><body><div class='mega-menu'><p>Products Developers Solutions</p></div>"
                "<div class='site-header-nav'><p>Home Pricing</p></div>"
                "<p>We retain personal data for 30 days after closure.</p></body></html>")
        out = normalize_html(html)
        self.assertNotIn("Products Developers", out)
        self.assertNotIn("Home Pricing", out)
        self.assertIn("retain personal data", out)

    def test_large_unrelated_change_needs_review(self):
        changed = "Completely new document about pricing tiers and marketing offers.\n" * 6
        self.assertEqual(classify_change(self.BASE, changed)["classification"], "REVIEW_REQUIRED")


if __name__ == "__main__":
    unittest.main()
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

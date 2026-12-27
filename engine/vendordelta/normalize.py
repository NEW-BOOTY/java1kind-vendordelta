# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Deterministic document normalization (directive Module C).

Removes presentation noise (scripts, styles, nav, header/footer, cookie
banners, tracking markup) while preserving legally meaningful text.
Normalization is pure and reproducible: same input -> same output, always.
Covered by regression tests in tests/test_normalize.py.
"""
import hashlib
import re
from html.parser import HTMLParser

from . import NORMALIZATION_VERSION

_DROP_TAGS = {"script", "style", "nav", "header", "footer", "noscript", "svg", "form", "button"}
_DROP_CLASS_HINTS = ("cookie", "banner", "newsletter", "popup", "modal", "tracking",
                     "menu", "nav", "header", "footer", "dropdown", "mega",
                     "breadcrumb", "sidebar", "promo", "toolbar", "site-head")
_BLOCK_TAGS = {"p", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "article", "td", "th"}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "") + " " + (attr.get("id") or "")
        if tag in _DROP_TAGS or any(h in classes.lower() for h in _DROP_CLASS_HINTS):
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self._skip_depth and (tag in _DROP_TAGS or tag in _BLOCK_TAGS):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if not self._skip_depth and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def normalize_html(html):
    parser = _TextExtractor()
    parser.feed(html)
    return normalize_text("".join(parser.parts))


def normalize_text(raw):
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    # Strip tracking query artefacts and session-like tokens embedded in text.
    text = re.sub(r"[?&](utm_[a-z]+|sessionid|sid|token)=[^\s&]+", "", text)
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            lines.append(line)
    # Collapse 3+ repeated identical consecutive lines (repeated footers/menus).
    deduped = []
    for line in lines:
        if not deduped or deduped[-1] != line:
            deduped.append(line)
    return "\n".join(deduped).strip() + ("\n" if deduped else "")


def content_hash(normalized_text):
    return hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()


def normalize_document(raw_bytes, content_type):
    """Return (normalized_text, hash, normalization_version)."""
    text = raw_bytes.decode("utf-8", errors="replace")
    if "html" in (content_type or ""):
        normalized = normalize_html(text)
    else:
        normalized = normalize_text(text)
    return normalized, content_hash(normalized), NORMALIZATION_VERSION
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

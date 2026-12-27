# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Deterministic change detection and materiality classification (Module D).

Classifications: NO_CHANGE, COSMETIC_CHANGE, POTENTIAL_MATERIAL_CHANGE,
MATERIAL_CHANGE, FETCH_FAILED, REVIEW_REQUIRED.

Material signals (rules, not guesses):
- a line naming a subprocessor/entity appears or disappears
- processing-location / country lines change
- retention-period language changes
- international-transfer language changes
Cosmetic: only whitespace/case/punctuation or very small non-material edits.
Everything else meaningful defaults to POTENTIAL_MATERIAL_CHANGE or
REVIEW_REQUIRED — never silently to NO_CHANGE.
"""
import difflib
import re

MATERIAL_PATTERNS = [
    ("subprocessor_change", re.compile(r"(sub-?processor|subprocessor)", re.I)),
    ("location_change", re.compile(r"(process(ed|ing)? (in|location)|located in|data cent(er|re) location)", re.I)),
    ("retention_change", re.compile(r"(retain(s|ed|ing)?\b|retention period|deleted after|\bdays after (closure|termination))", re.I)),
    ("transfer_change", re.compile(r"(international transfer|transfer(red)? (to|outside)|cross-border|standard contractual clauses|sccs?\b)", re.I)),
    ("security_commitment_change", re.compile(r"(encrypt(ed|ion)?|soc 2|iso 27001|penetration test|security measure)", re.I)),
]

_COSMETIC_MAX_RATIO = 0.02


def _lines(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _cosmetic_key(line):
    return re.sub(r"[^a-z0-9]+", "", line.lower())


def diff_lines(old_text, new_text):
    old, new = _lines(old_text), _lines(new_text)
    sm = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    added, removed = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("insert", "replace"):
            added.extend(new[j1:j2])
        if tag in ("delete", "replace"):
            removed.extend(old[i1:i2])
    return added, removed


def classify_change(old_text, new_text):
    """Return dict with classification, signals, added, removed."""
    if old_text == new_text:
        return {"classification": "NO_CHANGE", "signals": [], "added": [], "removed": []}
    added, removed = diff_lines(old_text, new_text)
    changed = added + removed
    if not changed:
        return {"classification": "NO_CHANGE", "signals": [], "added": [], "removed": []}
    # Cosmetic check: every changed line is identical after cosmetic folding,
    # or the change is tiny relative to document size.
    old_keys = sorted(_cosmetic_key(ln) for ln in _lines(old_text))
    new_keys = sorted(_cosmetic_key(ln) for ln in _lines(new_text))
    total = max(len(old_text), 1)
    changed_chars = sum(len(ln) for ln in changed)
    if old_keys == new_keys:
        return {"classification": "COSMETIC_CHANGE", "signals": [], "added": added, "removed": removed}
    # Wholesale replacement: too little of the original survives for a
    # reliable line-level diff — a human must review before we call it material.
    old_set, new_set = set(_lines(old_text)), set(_lines(new_text))
    retention = len(old_set & new_set) / max(len(old_set), 1)
    if retention < 0.2 and len(old_set) >= 3:
        return {"classification": "REVIEW_REQUIRED", "signals": ["wholesale_replacement"],
                "added": added, "removed": removed}
    signals = []
    for name, pattern in MATERIAL_PATTERNS:
        if any(pattern.search(ln) for ln in changed):
            signals.append(name)
    # False-positive guard (found live, 2026-10-27): navigation/menu variants
    # produce many short label fragments. A material call requires at least
    # one substantive changed line — sentence-like (long or punctuated) —
    # carrying the signal. Fragment-only changes go to human review instead.
    substantive = [ln for ln in changed if len(ln) >= 40 or "." in ln]
    substantive_signals = [name for name, pattern in MATERIAL_PATTERNS
                           if any(pattern.search(ln) for ln in substantive)]
    if "subprocessor_change" in signals and "subprocessor_change" not in substantive_signals:
        return {"classification": "REVIEW_REQUIRED",
                "signals": signals + ["fragment_only_change"],
                "added": added, "removed": removed}
    if "subprocessor_change" in signals and (added or removed):
        # Entity-level lines added/removed naming subprocessors = material.
        return {"classification": "MATERIAL_CHANGE", "signals": signals, "added": added, "removed": removed}
    if signals:
        return {"classification": "POTENTIAL_MATERIAL_CHANGE", "signals": signals, "added": added, "removed": removed}
    if changed_chars / total <= _COSMETIC_MAX_RATIO:
        return {"classification": "COSMETIC_CHANGE", "signals": [], "added": added, "removed": removed}
    return {"classification": "REVIEW_REQUIRED", "signals": [], "added": added, "removed": removed}
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

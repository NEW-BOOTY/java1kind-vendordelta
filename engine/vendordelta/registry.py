# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Vendor registry loader (Module A). Loads data/vendors.json into the store."""
import json
from pathlib import Path

from .auth import now_iso


def load_registry(store, registry_path):
    data = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    ts = now_iso()
    count = 0
    for vendor in data["vendors"]:
        store.upsert_vendor({
            "id": vendor["id"], "name": vendor["name"], "website": vendor["website"],
            "status": "active", "verification_status": vendor["verification_status"],
            "robots_status": "unknown", "created_at": ts,
            "documents": vendor["documents"],
        })
        count += 1
    return count
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

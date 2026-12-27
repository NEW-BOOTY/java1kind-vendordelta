# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Phase 5 backup & restore.

A backup is a directory containing:
- vendordelta.db — consistent SQLite copy (sqlite3 backup API)
- evidence.bundle — `git bundle` of the evidence repository (if present)
- manifest.json — file hashes, row counts, creation time, format version
Restore verifies the manifest hashes BEFORE touching the targets and
refuses a corrupt backup. Retention pruning keeps the newest N backups.
"""
import hashlib
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

from .auth import now_iso

FORMAT_VERSION = 1


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _row_counts(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        tables = ["vendors", "documents", "snapshots", "evidence", "changes", "orgs"]
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    finally:
        conn.close()


def create_backup(db_path, evidence_dir, backups_dir, at=None):
    at = at or now_iso()
    stamp = at.replace(":", "").replace("+00:00", "Z")[:16]
    target = Path(backups_dir) / f"backup-{stamp}"
    target.mkdir(parents=True, exist_ok=True)
    # Consistent DB copy via the sqlite3 backup API (safe on a live DB).
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(target / "vendordelta.db"))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    files = {"vendordelta.db": _sha256(target / "vendordelta.db")}
    evidence_dir = Path(evidence_dir)
    if (evidence_dir / ".git").exists():
        bundle = target / "evidence.bundle"
        subprocess.run(["git", "bundle", "create", str(bundle), "--all"],
                       cwd=evidence_dir, check=True, capture_output=True, timeout=60)
        files["evidence.bundle"] = _sha256(bundle)
    manifest = {
        "format": FORMAT_VERSION, "created_at": at, "files": files,
        "row_counts": _row_counts(target / "vendordelta.db"),
    }
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"backup_dir": str(target), "manifest": manifest}


def verify_backup(backup_dir):
    backup_dir = Path(backup_dir)
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        actual = _sha256(backup_dir / name)
        if actual != expected:
            return {"ok": False, "error": f"hash_mismatch:{name}"}
    counts = _row_counts(backup_dir / "vendordelta.db")
    if counts != manifest["row_counts"]:
        return {"ok": False, "error": "row_count_mismatch", "counts": counts}
    return {"ok": True, "manifest": manifest}


def restore_backup(backup_dir, db_path, evidence_dir):
    check = verify_backup(backup_dir)
    if not check["ok"]:
        return {"ok": False, "error": check["error"]}
    backup_dir = Path(backup_dir)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_dir / "vendordelta.db", db_path)
    bundle = backup_dir / "evidence.bundle"
    if bundle.exists():
        evidence_dir = Path(evidence_dir)
        if evidence_dir.exists():
            shutil.rmtree(evidence_dir)
        subprocess.run(["git", "clone", "-q", str(bundle), str(evidence_dir)],
                       check=True, capture_output=True, timeout=60)
    return {"ok": True, "restored_from": str(backup_dir)}


def prune_backups(backups_dir, keep=7):
    dirs = sorted(p for p in Path(backups_dir).glob("backup-*") if p.is_dir())
    removed = []
    for old in dirs[:-keep] if keep else dirs:
        shutil.rmtree(old)
        removed.append(str(old))
    return {"kept": min(keep, len(dirs)), "removed": removed}
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

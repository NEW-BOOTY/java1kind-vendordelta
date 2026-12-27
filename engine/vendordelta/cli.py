# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""VendorDelta CLI: load-registry | monitor | health | serve | digest | report |
scheduler | scheduler-status | process-retries | metrics | alerts | backup | restore"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

from vendordelta import evidence  # noqa: E402
from vendordelta.auth import now_iso  # noqa: E402
from vendordelta.monitor import health, run_monitoring  # noqa: E402
from vendordelta.notify import deliver_pending, queue_notification  # noqa: E402
from vendordelta.registry import load_registry  # noqa: E402
from vendordelta.store import Store  # noqa: E402

DB = os.environ.get("VENDORDELTA_DB", str(ROOT / "data" / "vendordelta.db"))
EVIDENCE_DIR = os.environ.get("VENDORDELTA_EVIDENCE_DIR", str(ROOT / "data" / "evidence"))


def main(argv):
    store = Store(DB)
    cmd = argv[1] if len(argv) > 1 else "health"
    if cmd == "load-registry":
        n = load_registry(store, ROOT / "data" / "vendors.json")
        print(json.dumps({"vendors_loaded": n}))
    elif cmd == "monitor":
        result = run_monitoring(store, EVIDENCE_DIR)
        delivered = deliver_pending(store, now_iso())
        print(json.dumps({"monitor": result, "notifications": delivered}, indent=2))
    elif cmd == "health":
        print(json.dumps(health(store), indent=2))
    elif cmd == "digest":
        queued = 0
        for org in store.query("SELECT id FROM orgs"):
            r = queue_notification(store, org["id"], "weekly_digest",
                                   f"digest:{org['id']}:{now_iso()[:10]}",
                                   {"kind": "weekly_digest"}, now_iso())
            queued += 1 if r.get("queued") else 0
        print(json.dumps({"digests_queued": queued, "delivered": deliver_pending(store, now_iso())}))
    elif cmd == "report":
        org_id = int(argv[2]) if len(argv) > 2 else 1
        pkg = evidence.build_package(store, org_id, "0000-01-01", "9999-12-31", now_iso())
        print(evidence.to_json(pkg))
    elif cmd == "scheduler":
        from vendordelta.scheduler import tick
        print(json.dumps(tick(store, EVIDENCE_DIR), indent=2, default=str))
    elif cmd == "scheduler-status":
        from vendordelta.scheduler import scheduler_status
        print(json.dumps(scheduler_status(store), indent=2, default=str))
    elif cmd == "process-retries":
        from vendordelta.ops import process_retries
        print(json.dumps(process_retries(store, EVIDENCE_DIR), indent=2))
    elif cmd == "metrics":
        from vendordelta.ops import latest_metrics
        print(json.dumps(latest_metrics(store), indent=2))
    elif cmd == "alerts":
        rows = store.query("SELECT * FROM ops_alerts ORDER BY id DESC LIMIT 50")
        print(json.dumps(rows, indent=2))
    elif cmd == "backup":
        from vendordelta.backup import create_backup, prune_backups
        result = create_backup(DB, EVIDENCE_DIR, ROOT / "data" / "backups")
        pruned = prune_backups(ROOT / "data" / "backups", keep=7)
        print(json.dumps({"backup": result, "pruned": pruned}, indent=2, default=str))
    elif cmd == "restore":
        from vendordelta.backup import restore_backup
        if len(argv) < 3:
            print("usage: cli.py restore <backup-dir>")
            return 2
        print(json.dumps(restore_backup(argv[2], DB, EVIDENCE_DIR), indent=2))
    elif cmd == "export-public":
        from vendordelta.reporting import public_export
        export = public_export(store, now_iso())
        target = ROOT / "src" / "data" / "status.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(export, indent=2), encoding="utf-8")
        print(json.dumps({"exported_to": str(target), "vendors": len(export["vendors"]),
                          "verified_changes": len(export["verified_changes"])}))
    elif cmd == "weekly-report":
        from vendordelta.reporting import build_weekly_report
        start = argv[2] if len(argv) > 2 else "0000-01-01"
        end = argv[3] if len(argv) > 3 else now_iso()
        report = build_weekly_report(store, start, end, now_iso())
        out_dir = ROOT / "reports" / "weekly"
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"weekly-{end[:10]}.md"
        target.write_text(report, encoding="utf-8")
        print(json.dumps({"report": str(target)}))
        print(report)
    elif cmd == "mark-change":
        # usage: cli.py mark-change <change_id> <verified|false_positive|unreviewed>
        if len(argv) < 4 or argv[3] not in ("verified", "false_positive", "unreviewed"):
            print("usage: cli.py mark-change <change_id> <verified|false_positive|unreviewed>")
            return 2
        store.execute("UPDATE changes SET review_status=? WHERE id=?", (argv[3], int(argv[2])))
        store.audit("cli", "change_review_status", f"change_id={argv[2]} status={argv[3]}", now_iso())
        print(json.dumps({"change_id": int(argv[2]), "review_status": argv[3]}))
    elif cmd == "serve":
        if not store.list_vendors():
            load_registry(store, ROOT / "data" / "vendors.json")
        from vendordelta.server import serve
        serve(store, EVIDENCE_DIR, port=int(os.environ.get("PORT", "8790")))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
# Copyright © 2026 Devin B. Royal. All Rights Reserved.

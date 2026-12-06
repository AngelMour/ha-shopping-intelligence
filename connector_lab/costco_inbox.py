"""Process newly downloaded Costco exports; never claim online collection freshness."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from contextlib import closing
from .costco_saved_export import preview
from .costco_import import HomeAssistant, transfer

NAME = re.compile(r"costco-receipts-\d{4}-\d{2}-\d{2}_to_\d{2}_\d{2}_\d{4}(?: \(\d+\))?\.json", re.I)
LIMIT = 32 * 1024 * 1024

def load(path):
    before = path.stat()
    if time.time() - before.st_mtime < 60:
        raise ValueError("File is too recent; defer until stable")
    with path.open("rb") as f:
        raw = f.read(LIMIT + 1)
    after = path.stat()
    if len(raw) > LIMIT or before.st_size != len(raw) or before.st_mtime_ns != after.st_mtime_ns or before.st_size != after.st_size:
        raise ValueError("File oversized or changed during read")
    return hashlib.sha256(raw).hexdigest(), raw

def process(inbox, state, client=None, max_age_hours=48, extra_inboxes=()):
    counts = dict(files=0, stale=0, unchanged=0, processed=0, imported=0, failed=0, deferred=0)
    with closing(sqlite3.connect(state, timeout=1)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS completed (digest TEXT PRIMARY KEY)")
        db.commit()
        # Serialize runs; checkpoint only after verified import.
        db.execute("BEGIN IMMEDIATE")
        roots = {root.resolve() for root in (inbox, *extra_inboxes)}
        paths = sorted(path for root in roots for path in root.iterdir())
        for path in paths:
            if not NAME.fullmatch(path.name) or not path.is_file() or path.is_symlink():
                continue
            counts["files"] += 1
            age = time.time() - path.stat().st_mtime
            if age < 60:
                counts["deferred"] += 1
                continue
            if age > max_age_hours * 3600:
                counts["stale"] += 1
                continue
            try:
                digest, raw = load(path)
                if db.execute("SELECT 1 FROM completed WHERE digest=?", (digest,)).fetchone():
                    counts["unchanged"] += 1
                    continue
                stats, receipts = preview(json.loads(raw))
                if stats["exclusions"] or not receipts:
                    raise ValueError("Export incomplete or empty")
                if client is None:
                    print(json.dumps(stats), flush=True)
                    continue
                result = transfer(client, receipts, progress=lambda m: print(m, flush=True))
                if result["verified"] != len(receipts):
                    raise ValueError("Verification incomplete")
                db.execute("INSERT INTO completed VALUES (?)", (digest,))
                counts["processed"] += 1
                counts["imported"] += result["imported"]
            except Exception as exc:
                counts["failed"] += 1
                print("Export failed: " + type(exc).__name__, flush=True)
                break
        db.commit()
    return counts

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inbox", type=Path)
    p.add_argument("--state", type=Path, required=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--downloads", type=Path, help="Also scan this folder for matching Costco exports")
    args = p.parse_args()
    try:
        client = HomeAssistant(os.environ.get("SHOPPING_HA_URL",""), os.environ.get("SHOPPING_HA_TOKEN","")) if args.apply else None
        # Preview uses in-memory checkpoints and never modifies the local state file.
        result = process(args.inbox, args.state if args.apply else ":memory:", client,
                         extra_inboxes=(args.downloads,) if args.downloads else ())
        print(json.dumps(result), flush=True)
        return 1 if result["failed"] else 0
    except Exception as exc:
        print("Inbox stopped: " + type(exc).__name__, flush=True)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())

"""Local Costco receipt preview. No network, imports, or persistent writes."""
import argparse
import json
from pathlib import Path
from .costco_saved_export import preview

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    args = parser.parse_args()
    try:
        with args.export.open("rb") as source:
            raw = source.read(32 * 1024 * 1024 + 1)
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError("Export exceeds size limit")
        data = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        stats, receipts = preview(data)
        stats["product_lines"] = sum(len(r["items"]) for r in receipts)
        stats["distinct_product_ids"] = len({p["product_id"] for r in receipts for p in r["items"]})
        stats["note"] = "Read-only preview; excluded receipts are not imported."
        print(json.dumps(stats, indent=2))
        return 0 if stats["eligible"] and not stats["exclusions"] else 1
    except (OSError, UnicodeError, ValueError, TypeError, ArithmeticError):
        print("Preview refused: unreadable, oversized, invalid or duplicate export.")
        return 2

if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only, household-scoped product-history lookup; never a live catalog."""
import re
import sqlite3
from contextlib import closing
from pathlib import Path

RETAILERS = ("walmart", "costco", "sams_club")
HOUSEHOLDS = ("tulsa", "rexburg")
STOP = {"a", "an", "and", "the", "of", "for", "with", "in"}

def tokens(value):
    return set(re.findall(r"[a-z0-9]+", value.casefold())) - STOP

def search_history(path, household, retailer, query, limit=5):
    """Return distinct historical names/IDs, never receipts or live prices."""
    if household not in HOUSEHOLDS or retailer not in RETAILERS:
        raise ValueError("Invalid household or retailer")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 120:
        raise ValueError("Invalid query")
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Invalid limit")
    requested = tokens(query)
    if not requested:
        return {"matches": [], "source": "purchase_history"}
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro",
                                 uri=True, timeout=5)) as conn:
        rows = conn.execute("""
            SELECT i.product, i.product_id, COUNT(DISTINCT r.receipt_id), MAX(r.purchased)
            FROM items i JOIN receipts r USING (retailer, receipt_id)
            LEFT JOIN household_overrides o USING (retailer, receipt_id)
            WHERE i.retailer=? AND COALESCE(o.household, r.household)=?
                  AND i.amount_cents >= 0
            GROUP BY i.product, i.product_id
        """, (retailer, household)).fetchall()
    ranked = []
    for name, pid, count, last in rows:
        present = tokens(name)
        overlap = requested & present
        if not overlap:
            continue
        # Require all nontrivial query words to match; no invented fuzzy equivalence.
        if not requested <= present:
            continue
        relevance = len(overlap) / max(len(present), 1)
        ranked.append((count, relevance, last, name, pid))
    ranked.sort(key=lambda x: (-x[0], -x[1], -int(x[2].replace("-", "")), x[3].casefold(), x[4]))
    seen = set()
    matches = []
    for count, _, last, name, pid in ranked:
        key = (pid or "", name.casefold()) if not pid else (pid, "")
        if key in seen:
            continue
        seen.add(key)
        matches.append({"product": name, "product_id": pid or None, "purchase_receipts": count,
                        "last_purchase": last, "retailer": retailer})
        if len(matches) >= limit:
            break
    return {"matches": matches, "source": "purchase_history"}

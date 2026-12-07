"""Local receipt store; independent of Home Assistant Recorder."""
import sqlite3
import re
from contextlib import closing
from datetime import date, timedelta, datetime, timezone
from statistics import median
from decimal import Decimal, InvalidOperation
from pathlib import Path

RETAILERS = {"walmart", "costco", "sams_club"}
# Explicit substitution group; never merge by fuzzy name similarity.
PRODUCT_GROUPS = {
    ("walmart", "44390948"): "fresh_bananas",
    ("walmart", "51259338"): "fresh_bananas",
}
GROUP_NAMES = {"fresh_bananas": "Fresh bananas (regular or organic)"}


class PurchaseStore:
    def __init__(self, path: str):
        self.path = path

    def _connect(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute("""CREATE TABLE IF NOT EXISTS receipts (
            retailer TEXT NOT NULL, receipt_id TEXT NOT NULL, purchased TEXT NOT NULL,
            total_cents INTEGER NOT NULL, PRIMARY KEY (retailer, receipt_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS items (
            retailer TEXT NOT NULL, receipt_id TEXT NOT NULL, line_id TEXT NOT NULL,
            product TEXT NOT NULL, quantity TEXT NOT NULL, amount_cents INTEGER NOT NULL,
            PRIMARY KEY(retailer, receipt_id, line_id))""")
        # Serialize schema migration across concurrent executor jobs.
        conn.execute("BEGIN IMMEDIATE")
        try:
            for table, column, definition in (
                ("receipts", "household", "TEXT NOT NULL DEFAULT 'unknown'"),
                ("items", "product_id", "TEXT NOT NULL DEFAULT ''"),
                ("items", "unit_price_cents", "INTEGER"),
            ):
                if column not in {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            conn.execute("""CREATE TABLE IF NOT EXISTS sync_status (
                retailer TEXT PRIMARY KEY, status TEXT NOT NULL,
                last_attempt TEXT NOT NULL, last_success TEXT)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS recommendation_dismissals (
                household TEXT NOT NULL, retailer TEXT NOT NULL, product_key TEXT NOT NULL,
                last_purchase TEXT NOT NULL, until_date TEXT NOT NULL,
                PRIMARY KEY (household, retailer, product_key, last_purchase))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS household_overrides (
                retailer TEXT NOT NULL, receipt_id TEXT NOT NULL, household TEXT NOT NULL,
                PRIMARY KEY (retailer, receipt_id))""")
            conn.commit()
        except Exception:
            conn.rollback()
            conn.close()
            raise
        return conn

    @staticmethod
    def _cents(value):
        amount = Decimal(str(value))
        if not amount.is_finite() or amount != amount.quantize(Decimal("0.01")):
            raise ValueError("Expected currency with at most two decimal places")
        return int(amount * 100)

    def import_receipt(self, receipt):
        retailer = receipt["retailer"]
        if retailer not in RETAILERS:
            raise ValueError("Unsupported retailer")
        receipt_id = str(receipt["receipt_id"]).strip()
        if not receipt_id:
            raise ValueError("Missing receipt identifier")
        purchased = date.fromisoformat(receipt["purchased"]).isoformat()
        total = self._cents(receipt["total"])
        household = receipt.get("household", "unknown")
        if household not in {"tulsa", "rexburg", "unknown"}:
            raise ValueError("Invalid household label")
        lines = []
        for line in receipt["items"]:
            line_id = str(line["line_id"]).strip()
            product = str(line["product"]).strip()
            quantity = Decimal(str(line["quantity"]))
            if not line_id or not product or not quantity.is_finite() or quantity <= 0:
                raise ValueError("Invalid receipt line")
            product_id = str(line.get("product_id") or "").strip()
            unit_price = line.get("unit_price")
            unit_cents = self._cents(unit_price) if unit_price is not None else None
            lines.append((retailer, receipt_id, line_id, product, str(quantity), self._cents(line["amount"]), product_id, unit_cents))
        if len({line[2] for line in lines}) != len(lines):
            raise ValueError("Duplicate line identifier")
        with closing(self._connect()) as conn, conn:
            # Keep the exporter-provided label as source evidence; overrides are separate.
            conn.execute("INSERT OR REPLACE INTO receipts (retailer, receipt_id, purchased, total_cents, household) VALUES (?, ?, ?, ?, ?)", (retailer, receipt_id, purchased, total, household))
            conn.execute("DELETE FROM items WHERE retailer=? AND receipt_id=?", (retailer, receipt_id))
            conn.executemany("INSERT INTO items (retailer, receipt_id, line_id, product, quantity, amount_cents, product_id, unit_price_cents) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", lines)

    def delete_receipt(self, retailer: str, receipt_id: str):
        """Remove exactly one receipt and its lines in one transaction."""
        if retailer not in RETAILERS or not isinstance(receipt_id, str) or not receipt_id.strip():
            raise ValueError("Invalid receipt identifier")
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM items WHERE retailer=? AND receipt_id=?", (retailer, receipt_id))
            conn.execute("DELETE FROM household_overrides WHERE retailer=? AND receipt_id=?", (retailer, receipt_id))
            result = conn.execute("DELETE FROM receipts WHERE retailer=? AND receipt_id=?", (retailer, receipt_id))
            return result.rowcount == 1

    def lookup_receipt(self, retailer, receipt_id):
        """Read only an exact retailer/receipt pair; no item or payment details."""
        if retailer not in RETAILERS or not isinstance(receipt_id, str) or not receipt_id.strip():
            raise ValueError("Invalid receipt identifier")
        with closing(sqlite3.connect(Path(self.path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as conn:
            row = conn.execute(
                "SELECT purchased FROM receipts WHERE retailer=? AND receipt_id=?",
                (retailer, receipt_id.strip()),
            ).fetchone()
            return {"found": row is not None, "purchased": row[0] if row else None}

    def household_review(self, limit=25, offset=0, household="unknown", filters=None, include_suggestions=False):
        """Filter effective household receipts without exposing payment or address data."""
        if household not in ("tulsa", "rexburg", "unknown"):
            raise ValueError("Invalid household")
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 100000:
            raise ValueError("Invalid pagination")
        filters = {} if filters is None else filters
        if not isinstance(filters, dict) or set(filters) - {"product", "retailer", "date_from", "date_to", "min_cents", "max_cents"}:
            raise ValueError("Invalid filters")
        where = ["COALESCE(o.household,r.household)=?"]
        params = [household]
        product = filters.get("product", "")
        if not isinstance(product, str) or len(product) > 100:
            raise ValueError("Invalid product search")
        if product.strip():
            where.append("EXISTS (SELECT 1 FROM items i WHERE i.retailer=r.retailer AND i.receipt_id=r.receipt_id AND instr(lower(i.product),lower(?))>0)")
            params.append(product.strip())
        retailer = filters.get("retailer", "")
        if retailer:
            if retailer not in RETAILERS:
                raise ValueError("Invalid retailer")
            where.append("r.retailer=?")
            params.append(retailer)
        for key, operator in (("date_from", ">="), ("date_to", "<=")):
            value = filters.get(key, "")
            if value:
                if not isinstance(value,str) or date.fromisoformat(value).isoformat() != value:
                    raise ValueError("Invalid date")
                where.append(f"r.purchased{operator}?")
                params.append(value)
        for key, operator in (("min_cents", ">="), ("max_cents", "<=")):
            if key in filters:
                value = filters[key]
                if type(value) is not int or not 0 <= value <= 100000000:
                    raise ValueError("Invalid amount")
                where.append(f"r.total_cents{operator}?")
                params.append(value)
        if filters.get("date_from") and filters.get("date_to") and filters["date_from"] > filters["date_to"]:
            raise ValueError("Invalid date range")
        if filters.get("min_cents",0) > filters.get("max_cents",100000000):
            raise ValueError("Invalid amount range")
        joined = " FROM receipts r LEFT JOIN household_overrides o USING (retailer,receipt_id) WHERE " + " AND ".join(where)
        with closing(self._connect()) as conn:
            conn.execute("BEGIN")
            counts = dict(conn.execute("""
                SELECT COALESCE(o.household,r.household), COUNT(*)
                FROM receipts r LEFT JOIN household_overrides o USING (retailer, receipt_id)
                GROUP BY COALESCE(o.household,r.household)
            """))
            matched = conn.execute("SELECT COUNT(*)"+joined,params).fetchone()[0]
            rows = conn.execute("""SELECT r.retailer,r.receipt_id,r.purchased,r.total_cents,r.household,
                       COALESCE(o.household,r.household), o.household IS NOT NULL,
                       (SELECT COUNT(*) FROM items i WHERE i.retailer=r.retailer AND i.receipt_id=r.receipt_id)
                """+joined+" ORDER BY r.purchased DESC,r.retailer,r.receipt_id LIMIT ? OFFSET ?", (*params,limit,offset)).fetchall()
            result = {"counts": {k: counts.get(k,0) for k in ("tulsa","rexburg","unknown")},
                    "matched":matched, "offset":offset, "limit":limit, "household":household, "receipts":[
                        {"retailer":r,"receipt_id":i,"purchased":d,"total_cents":t,"source_household":h,
                         "effective_household":e,"manual_override":bool(m),"item_count":n}
                        for r,i,d,t,h,e,m,n in rows]}
            if include_suggestions is True and household == "unknown":
                suggestions = self._household_suggestions_snapshot(conn)
                by_receipt = {(s["retailer"],s["receipt_id"]):s for s in suggestions["suggestions"]}
                result["suggestion_counts"] = suggestions["counts"]
                for receipt in result["receipts"]:
                    evidence = by_receipt.get((receipt["retailer"],receipt["receipt_id"]))
                    if evidence is not None:
                        receipt["suggestion"] = {key:evidence[key] for key in
                            ("household","strength","supporting_products","conflicting_products",
                             "matched_products","identified_products","reason")}
            return result

    @staticmethod
    def _household_product_vote(products, history, totals, min_share=0.25):
        """Conservative heuristic, not a calibrated probability.

        Compare per-receipt prevalence within each retailer. Repeated purchases
        on distinct known receipts matter; quantities and duplicate lines do not.
        """
        if min(totals.get("tulsa",0), totals.get("rexburg",0)) < 10:
            return {"household":None,"strength":"insufficient","supporting_products":0,
                    "conflicting_products":0,"matched_products":0,"reason":"limited_history"}
        votes = {"tulsa":0,"rexburg":0}
        matched = 0
        for product_id in set(products):
            a,b = history.get(product_id,(0,0))
            if a+b:
                matched += 1
            # Add one pseudo-observation to each side to temper rare products.
            pa = (a+1)/(totals["tulsa"]+2)
            pb = (b+1)/(totals["rexburg"]+2)
            if a >= 3 and pa >= 3*pb:
                votes["tulsa"] += 1
            elif b >= 3 and pb >= 3*pa:
                votes["rexburg"] += 1
        winner = max(votes,key=votes.get)
        other = "rexburg" if winner == "tulsa" else "tulsa"
        support, conflict = votes[winner], votes[other]
        # Abstain on contradictory evidence or a single distinctive product.
        suggested = support >= 2 and conflict == 0 and support >= len(set(products))*min_share
        strength = ("stronger" if support >= 4 and support >= len(set(products))*0.25 else "moderate") if suggested else "insufficient"
        return {"household":winner if suggested else None,"strength":strength,
                "supporting_products":support,"conflicting_products":conflict,
                "matched_products":matched,
                "reason":"product_history" if suggested else ("conflicting_history" if conflict else "limited_evidence")}

    def household_calibration(self):
        """Aggregate leave-one-receipt-out evaluation; never changes labels.

        Source labels are reference labels, not independently verified truth.
        Manual overrides and unassigned receipts are excluded from training
        and validation to avoid reinforcing earlier recommendations.
        """
        with closing(self._connect()) as conn:
            conn.execute("BEGIN")
            known = conn.execute("""
                SELECT r.retailer,r.receipt_id,r.household
                FROM receipts r LEFT JOIN household_overrides o USING(retailer,receipt_id)
                WHERE r.household IN ('tulsa','rexburg') AND o.household IS NULL
            """).fetchall()
            products = {}
            for retailer,rid,pid in conn.execute("""
                SELECT DISTINCT i.retailer,i.receipt_id,i.product_id
                FROM items i JOIN receipts r USING(retailer,receipt_id)
                LEFT JOIN household_overrides o USING(retailer,receipt_id)
                WHERE i.product_id!='' AND r.household IN ('tulsa','rexburg') AND o.household IS NULL
            """):
                products.setdefault((retailer,rid),set()).add(pid)
            totals, history = {}, {}
            for retailer,rid,household in known:
                counts = totals.setdefault(retailer,{"tulsa":0,"rexburg":0})
                counts[household] += 1
                table = history.setdefault(retailer,{})
                for pid in products.get((retailer,rid),set()):
                    table.setdefault(pid,[0,0])[0 if household=="tulsa" else 1] += 1
            variants = {"current_25pct":0.25,"candidate_two_distinctive":0.0}
            metrics = {key:{h:{"reference":0,"tulsa":0,"rexburg":0,"abstain":0}
                            for h in ("tulsa","rexburg")} for key in variants}
            coverage = {h:{"receipts":0,"with_product_ids":0} for h in ("tulsa","rexburg","unknown")}
            for retailer,rid,household in known:
                ids = products.get((retailer,rid),set())
                coverage[household]["receipts"] += 1
                coverage[household]["with_product_ids"] += bool(ids)
                # Remove held-out receipt from both denominator and counts.
                counts = dict(totals[retailer])
                counts[household] -= 1
                index = 0 if household=="tulsa" else 1
                heldout = {}
                for pid in ids:
                    pair = list(history[retailer][pid])
                    pair[index] -= 1
                    heldout[pid] = pair
                for key,share in variants.items():
                    prediction = self._household_product_vote(ids,heldout,counts,min_share=share)["household"]
                    metrics[key][household]["reference"] += 1
                    metrics[key][household][prediction or "abstain"] += 1
            unknown = conn.execute("""
                SELECT r.retailer,r.receipt_id,EXISTS(
                    SELECT 1 FROM items i WHERE i.retailer=r.retailer
                    AND i.receipt_id=r.receipt_id AND i.product_id!='')
                FROM receipts r LEFT JOIN household_overrides o USING(retailer,receipt_id)
                WHERE COALESCE(o.household,r.household)='unknown'
            """).fetchall()
            coverage["unknown"] = {"receipts":len(unknown),"with_product_ids":sum(row[2] for row in unknown)}
            return {"method":"leave_one_receipt_out_v1","coverage":coverage,
                    "metrics":metrics,"reference":"retailer source labels without manual overrides",
                    "note":"Reference labels may be wrong; retrospective testing is not independent validation."}

    def household_suggestions(self, limit=25, offset=0):
        """Read-only suggestions from known, same-retailer purchase history."""
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 100000:
            raise ValueError("Invalid pagination")
        with closing(self._connect()) as conn:
            conn.execute("BEGIN")
            result = self._household_suggestions_snapshot(conn)
            return {**result,"offset":offset,"limit":limit,
                    "suggestions":result["suggestions"][offset:offset+limit]}

    def _household_suggestions_snapshot(self, conn):
        """Calculate suggestions within the caller's consistent read transaction."""
        known = conn.execute("""
            SELECT r.retailer,COALESCE(o.household,r.household),COUNT(*)
            FROM receipts r LEFT JOIN household_overrides o USING(retailer,receipt_id)
            WHERE COALESCE(o.household,r.household) IN ('tulsa','rexburg')
            GROUP BY r.retailer,COALESCE(o.household,r.household)
        """).fetchall()
        totals = {}
        for retailer,household,n in known:
            totals.setdefault(retailer,{})[household] = n
        rows = conn.execute("""
            SELECT i.retailer,i.product_id,COALESCE(o.household,r.household),
                   COUNT(DISTINCT i.receipt_id)
            FROM items i JOIN receipts r USING(retailer,receipt_id)
            LEFT JOIN household_overrides o USING(retailer,receipt_id)
            WHERE i.product_id != '' AND COALESCE(o.household,r.household) IN ('tulsa','rexburg')
            GROUP BY i.retailer,i.product_id,COALESCE(o.household,r.household)
        """).fetchall()
        history = {}
        for retailer,product_id,household,n in rows:
            pair = history.setdefault(retailer,{}).setdefault(product_id,[0,0])
            pair[0 if household == "tulsa" else 1] = n
        unknown = conn.execute("""
            SELECT r.retailer,r.receipt_id,r.purchased,r.total_cents
            FROM receipts r LEFT JOIN household_overrides o USING(retailer,receipt_id)
            WHERE COALESCE(o.household,r.household)='unknown'
            ORDER BY r.purchased DESC,r.retailer,r.receipt_id
        """).fetchall()
        products = {}
        for retailer,rid,product_id in conn.execute("""
            SELECT DISTINCT i.retailer,i.receipt_id,i.product_id
            FROM items i JOIN receipts r USING(retailer,receipt_id)
            LEFT JOIN household_overrides o USING(retailer,receipt_id)
            WHERE i.product_id!='' AND COALESCE(o.household,r.household)='unknown'
        """):
            products.setdefault((retailer,rid),set()).add(product_id)
        result = []
        counts = {"tulsa":0,"rexburg":0,"unknown":0}
        for retailer,rid,purchased,total in unknown:
            ids = products.get((retailer,rid),set())
            vote = self._household_product_vote(ids,history.get(retailer,{}),totals.get(retailer,{}),min_share=0.0)
            counts[vote["household"] or "unknown"] += 1
            result.append({"retailer":retailer,"receipt_id":rid,"purchased":purchased,
                           "total_cents":total,"identified_products":len(ids),**vote})
        return {"counts":counts,"total":len(result),"suggestions":result,
                "method":"product_prevalence_v2_tiered",
                "note":"Heuristic suggestions only; no location verification or automatic assignment."}

    def household_receipt_items(self, retailer, receipt_id, limit=40, offset=0):
        """Bounded exact-receipt item list; no credentials or payment metadata."""
        if retailer not in RETAILERS or not isinstance(receipt_id,str) or not 1 <= len(receipt_id) <= 128:
            raise ValueError("Invalid receipt")
        if type(limit) is not int or not 1 <= limit <= 40 or type(offset) is not int or not 0 <= offset <= 100000:
            raise ValueError("Invalid pagination")
        with closing(self._connect()) as conn:
            conn.execute("BEGIN")
            if not conn.execute("SELECT 1 FROM receipts WHERE retailer=? AND receipt_id=?",(retailer,receipt_id)).fetchone():
                raise ValueError("Receipt not found")
            count=conn.execute("SELECT COUNT(*) FROM items WHERE retailer=? AND receipt_id=?",(retailer,receipt_id)).fetchone()[0]
            rows=conn.execute("""SELECT product,quantity,amount_cents FROM items WHERE retailer=? AND receipt_id=?
                              ORDER BY line_id LIMIT ? OFFSET ?""",(retailer,receipt_id,limit,offset)).fetchall()
            return {"count":count,"limit":limit,"offset":offset,"items":[{"product":p[:500],"quantity":q[:50],"amount_cents":a} for p,q,a in rows]}

    def set_household_override(self, retailer, receipt_id, household, expected_household):
        """Set a reversible exact-receipt override; None restores exporter evidence."""
        if retailer not in RETAILERS or not isinstance(receipt_id,str) or not receipt_id.strip():
            raise ValueError("Invalid receipt identifier")
        if household not in ("tulsa","rexburg","unknown",None) or expected_household not in ("tulsa","rexburg","unknown"):
            raise ValueError("Invalid household")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("""
                SELECT r.household, COALESCE(o.household,r.household)
                FROM receipts r LEFT JOIN household_overrides o USING (retailer,receipt_id)
                WHERE r.retailer=? AND r.receipt_id=?
            """, (retailer,receipt_id)).fetchone()
            if row is None or row[1] != expected_household:
                raise ValueError("Receipt missing or household changed; review again")
            if household is None:
                conn.execute("DELETE FROM household_overrides WHERE retailer=? AND receipt_id=?", (retailer,receipt_id))
            else:
                conn.execute("INSERT OR REPLACE INTO household_overrides VALUES (?,?,?)", (retailer,receipt_id,household))
            return {"source_household":row[0], "effective_household":household if household is not None else row[0]}

    def record_sync(self, retailer, status, attempted):
        if retailer not in RETAILERS or status not in {"ok", "failed"}:
            raise ValueError("Invalid sync status")
        stamp = datetime.fromisoformat(attempted.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Timezone required")
        stamp = stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
        with closing(self._connect()) as conn, conn:
            conn.execute("""INSERT INTO sync_status VALUES (?, ?, ?, ?)
                ON CONFLICT(retailer) DO UPDATE SET
                status=CASE WHEN excluded.last_attempt >= sync_status.last_attempt THEN excluded.status ELSE sync_status.status END,
                last_attempt=MAX(sync_status.last_attempt, excluded.last_attempt),
                last_success=CASE WHEN excluded.last_success IS NOT NULL AND
                (sync_status.last_success IS NULL OR excluded.last_success > sync_status.last_success)
                THEN excluded.last_success ELSE sync_status.last_success END""",
                (retailer, status, stamp, stamp if status == "ok" else None))

    def sync_status(self):
        with closing(self._connect()) as conn:
            return {r: {"status": s, "last_attempt": a, "last_success": t}
                    for r, s, a, t in conn.execute("SELECT retailer,status,last_attempt,last_success FROM sync_status")}

    def dismiss(self, household, retailer, product_key, last_purchase, today, days):
        if household not in {"tulsa", "rexburg"} or retailer not in RETAILERS:
            raise ValueError("Invalid household or retailer")
        purchased = date.fromisoformat(last_purchase).isoformat()
        until = (date.fromisoformat(today) + timedelta(days=days)).isoformat()
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM recommendation_dismissals WHERE until_date<=?", (today,))
            conn.execute("INSERT OR REPLACE INTO recommendation_dismissals VALUES (?,?,?,?,?)",
                         (household, retailer, product_key, purchased, until))

    def restore_dismissals(self, household):
        if household not in {"tulsa", "rexburg"}:
            raise ValueError("Invalid household")
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM recommendation_dismissals WHERE household=?", (household,))

    def recommendations(self, household, today, limit=20):
        """Conservative purchase-cycle estimates, not measured inventory."""
        if household not in {"tulsa", "rexburg"}:
            raise ValueError("Explicit household required")
        today = date.fromisoformat(today)
        cutoff = (today - timedelta(days=365)).isoformat()
        with closing(sqlite3.connect(Path(self.path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as conn:
            rows = conn.execute("""
                SELECT i.retailer, i.product_id, i.product, r.purchased, i.quantity
                FROM items i JOIN receipts r USING (retailer, receipt_id)
                LEFT JOIN household_overrides o USING (retailer, receipt_id)
                WHERE COALESCE(o.household,r.household)=? AND r.purchased BETWEEN ? AND ?
                AND i.product_id <> ''
                ORDER BY r.purchased, i.product
            """, (household, cutoff, today.isoformat())).fetchall()
            dismissed = set(conn.execute(
                "SELECT retailer,product_key,last_purchase FROM recommendation_dismissals WHERE household=? AND until_date>?",
                (household, today.isoformat()),
            ).fetchall())
        groups = {}
        for retailer, product_id, name, purchased, quantity in rows:
            family = PRODUCT_GROUPS.get((retailer, product_id))
            key = (retailer, family or product_id)
            group = groups.setdefault(key, {"dates": set(), "name": name, "ids": set(), "family": family, "quantities": {}})
            group["dates"].add(date.fromisoformat(purchased))
            group["ids"].add(product_id)
            day = date.fromisoformat(purchased)
            group["quantities"][day] = group["quantities"].get(day, Decimal(0)) + Decimal(quantity)
            group["name"] = GROUP_NAMES[family] if family else name
        results = []
        for (retailer, product_id), group in groups.items():
            dates = sorted(group["dates"])
            if len(dates) < 4:
                continue
            gaps = [(b-a).days for a,b in zip(dates, dates[1:])]
            cycle = median(gaps)
            if not 3 <= cycle <= 90:
                continue
            variability = median(abs(gap-cycle) for gap in gaps) / cycle
            if variability > 0.5:
                continue
            elapsed = (today-dates[-1]).days
            if elapsed > cycle * 3:
                continue
            due = dates[-1] + timedelta(days=round(cycle))
            remaining = (due-today).days
            if remaining > 7:
                continue
            quantities = group["quantities"]
            typical_quantity = None if group["family"] else float(median(quantities.values()))
            last_quantity = None if group["family"] else float(quantities[dates[-1]])
            results.append({
                "retailer": retailer, "product_id": product_id if not group["family"] else None,
                "product_group": group["family"], "source_product_ids": sorted(group["ids"]), "product": group["name"],
                "purchase_days": len(dates), "median_interval_days": cycle,
                "typical_purchase_quantity": typical_quantity, "last_purchase_quantity": last_quantity,
                "last_purchase": dates[-1].isoformat(), "expected_date": due.isoformat(),
                "days_until_expected": remaining,
                "status": "review" if remaining < -min(14, cycle) else "overdue" if remaining < 0 else "due_today" if remaining == 0 else "upcoming",
                "confidence": "higher" if len(dates) >= 6 and variability <= 0.25 else "moderate",
            })
        before = len(results)
        results = [r for r in results if (r["retailer"], r["product_group"] or r["product_id"], r["last_purchase"]) not in dismissed]
        hidden_count = before - len(results)
        results.sort(key=lambda x: (x["status"] == "review", x["confidence"] != "higher", x["days_until_expected"], -x["purchase_days"], x["product"]))
        return {"household": household, "as_of": today.isoformat(), "candidate_count": len(results), "dismissed_count": hidden_count,
                "counts": {status: sum(r["status"] == status for r in results) for status in ("overdue", "due_today", "upcoming", "review")},
                "recommendations": results[:limit]}

    def summary(self, month: str):
        with closing(self._connect()) as conn:
            counts = dict(conn.execute("SELECT retailer, SUM(total_cents) FROM receipts WHERE substr(purchased,1,7)=? GROUP BY retailer", (month,)))
            return {
                "monthly_cents": {r: counts.get(r, 0) for r in sorted(RETAILERS)},
                "receipt_count": conn.execute("SELECT COUNT(*) FROM receipts").fetchone()[0],
                "products_tracked": conn.execute("SELECT COUNT(*) FROM (SELECT DISTINCT retailer, CASE WHEN product_id <> '' THEN 'id:' || product_id ELSE 'name:' || lower(trim(product)) END FROM items)").fetchone()[0],
                "last_purchase": conn.execute("SELECT MAX(purchased) FROM receipts").fetchone()[0],
            }


_HISTORY_STOP = {"a", "an", "and", "the", "of", "for", "with", "in"}

def _history_tokens(value):
    return set(re.findall(r"[a-z0-9]+", value.casefold())) - _HISTORY_STOP

def search_history(path, household, retailer, query, limit=5):
    """Return distinct historical names/IDs, never receipts or live prices."""
    if household not in ('tulsa', 'rexburg') or retailer not in RETAILERS:
        raise ValueError("Invalid household or retailer")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 120:
        raise ValueError("Invalid query")
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Invalid limit")
    requested = _history_tokens(query)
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
        present = _history_tokens(name)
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

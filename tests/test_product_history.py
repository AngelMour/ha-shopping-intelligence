"""Standalone synthetic tests for the read-only product search."""
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "history", ROOT / "custom_components/shopping_intelligence/product_history.py"
)
history = importlib.util.module_from_spec(spec)
spec.loader.exec_module(history)


class ProductHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "purchases.sqlite3"
        with sqlite3.connect(self.path) as db:
            db.executescript("""
                CREATE TABLE receipts(retailer TEXT, receipt_id TEXT, purchased TEXT, household TEXT);
                CREATE TABLE items(retailer TEXT, receipt_id TEXT, product TEXT, product_id TEXT, amount_cents INTEGER);
                CREATE TABLE household_overrides(retailer TEXT, receipt_id TEXT, household TEXT);
            """)
            receipts = [
                ("walmart", "a", "2026-01-01", "tulsa"),
                ("walmart", "b", "2026-02-01", "tulsa"),
                ("walmart", "c", "2026-03-01", "rexburg"),
                ("walmart", "d", "2026-04-01", "unknown"),
                ("walmart", "e", "2026-05-01", "rexburg"),
                ("costco", "a", "2026-06-01", "tulsa"),
            ]
            db.executemany("INSERT INTO receipts VALUES (?,?,?,?)", receipts)
            db.executemany("INSERT INTO items VALUES (?,?,?,?,?)", [
                ("walmart", "a", "Synthetic Shampoo 2 in 1", "001", 500),
                ("walmart", "a", "Synthetic Shampoo 2 in 1", "001", 500),
                ("walmart", "b", "Synthetic Shampoo 2 in 1", "001", 500),
                ("walmart", "c", "Other Household Shampoo", "002", 500),
                ("walmart", "d", "Unknown Household Shampoo", "003", 500),
                ("walmart", "e", "Override Shampoo", "004", 500),
                ("walmart", "b", "Synthetic Milk", "005", 500),
                ("walmart", "b", "Returned Shampoo", "006", -500),
                ("costco", "a", "Bulk Shampoo", "007", 1000),
            ])
            db.execute("INSERT INTO household_overrides VALUES (?,?,?)", ("walmart", "e", "tulsa"))

    def search(self, query, **kwargs):
        return history.search_history(self.path, kwargs.get("household", "tulsa"),
            kwargs.get("retailer", "walmart"), query, kwargs.get("limit", 5))["matches"]

    def test_rank_and_scope(self):
        matches = self.search("shampoo")
        self.assertEqual([m["product_id"] for m in matches], ["001", "004"])
        self.assertEqual(matches[0]["purchase_receipts"], 2)
        self.assertEqual(matches[0]["last_purchase"], "2026-02-01")
        self.assertNotIn("receipt_id", matches[0])
        self.assertNotIn("price", matches[0])

    def test_other_household_and_retailer(self):
        self.assertEqual([m["product_id"] for m in self.search("shampoo", household="rexburg")], ["002"])
        self.assertEqual([m["product_id"] for m in self.search("shampoo", retailer="costco")], ["007"])

    def test_specific_words_and_no_match(self):
        self.assertEqual([m["product_id"] for m in self.search("2 in 1 shampoo")], ["001"])
        self.assertEqual(self.search("shampoo unicorn"), [])
        self.assertEqual(self.search("unicorn"), [])

    def test_limits_and_validation(self):
        self.assertEqual(len(self.search("shampoo", limit=1)), 1)
        for kw in ({"household": "unknown"}, {"retailer": "other"}, {"limit": 11}):
            with self.assertRaises(ValueError):
                self.search("shampoo", **kw)
        with self.assertRaises(ValueError):
            self.search(" ")

    def test_read_only_and_missing_database(self):
        before = self.path.read_bytes()
        self.search("shampoo")
        self.assertEqual(before, self.path.read_bytes())
        missing = self.path.parent / "missing.sqlite3"
        with self.assertRaises(sqlite3.OperationalError):
            history.search_history(missing, "tulsa", "walmart", "shampoo")
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()

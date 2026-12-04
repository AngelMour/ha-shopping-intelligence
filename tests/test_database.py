import importlib.util
from pathlib import Path
import tempfile
import unittest
spec = importlib.util.spec_from_file_location("purchase_database", Path(__file__).resolve().parents[1] / "custom_components/shopping_intelligence/database.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class PurchaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = module.PurchaseStore(str(Path(self.tmp.name) / "test.sqlite3"))
        self.receipt = dict(retailer="walmart",receipt_id="synthetic-1",purchased="2026-12-04",total="3.49",items=[dict(line_id="1",product="Milk",quantity="1",amount="3.49")])
    def test_empty(self):
        self.assertEqual(self.store.summary("2026-12")["receipt_count"], 0)
    def test_duplicate(self):
        self.store.import_receipt(self.receipt)
        self.store.import_receipt(self.receipt)
        s = self.store.summary("2026-12")
        self.assertEqual(s["receipt_count"], 1)
        self.assertEqual(s["monthly_cents"]["walmart"], 349)
        self.assertEqual(s["products_tracked"], 1)
    def test_replace(self):
        self.store.import_receipt(self.receipt)
        self.receipt["items"] = []
        self.receipt["total"] = "0"
        self.store.import_receipt(self.receipt)
        self.assertEqual(self.store.summary("2026-12")["products_tracked"],0)
    def test_reject_invalid(self):
        self.receipt["retailer"] = "unsupported"
        with self.assertRaises(ValueError): self.store.import_receipt(self.receipt)
    def test_month(self):
        self.assertEqual(self.store.summary("2026-11")["monthly_cents"]["walmart"], 0)
    def test_delete_exact_receipt(self):
        self.store.import_receipt(self.receipt)
        self.store.import_receipt(dict(self.receipt, retailer="costco"))
        self.assertTrue(self.store.delete_receipt("walmart", "synthetic-1"))
        self.assertFalse(self.store.delete_receipt("walmart", "synthetic-1"))
        s = self.store.summary("2026-12")
        self.assertEqual(s["receipt_count"], 1)
        self.assertEqual(s["monthly_cents"]["walmart"], 0)
        self.assertEqual(s["monthly_cents"]["costco"], 349)
        self.assertEqual(s["products_tracked"], 1)
    def test_delete_last_receipt(self):
        self.store.import_receipt(self.receipt)
        self.store.delete_receipt("walmart", "synthetic-1")
        s = self.store.summary("2026-12")
        self.assertEqual(s["products_tracked"], 0)
        self.assertIsNone(s["last_purchase"])
    def test_persistence(self):
        self.store.import_receipt(self.receipt)
        reopened = module.PurchaseStore(self.store.path)
        self.assertEqual(reopened.summary("2026-12")["receipt_count"], 1)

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

    def test_household_review_empty(self):
        self.assertEqual(self.store.household_review()["counts"], {"tulsa":0,"rexburg":0,"unknown":0})

    def test_household_review_pagination(self):
        for n in range(3):
            self.store.import_receipt(dict(self.receipt, receipt_id=f"synthetic-{n}", purchased=f"2026-12-0{n+1}"))
        first = self.store.household_review(2,0)
        second = self.store.household_review(2,2)
        self.assertEqual(first["counts"]["unknown"],3)
        self.assertEqual([r["receipt_id"] for r in first["receipts"]], ["synthetic-2","synthetic-1"])
        self.assertEqual([r["receipt_id"] for r in second["receipts"]], ["synthetic-0"])
        with self.assertRaises(ValueError):
            self.store.household_review(101)
        with self.assertRaises(ValueError):
            self.store.household_review(25,-1)

    def test_override_survives_import_and_restore(self):
        self.store.import_receipt(self.receipt)
        before = self.store.summary("2026-12")
        result = self.store.set_household_override("walmart","synthetic-1","tulsa","unknown")
        self.assertEqual(result, {"source_household":"unknown","effective_household":"tulsa"})
        self.store.import_receipt(dict(self.receipt, household="rexburg"))
        reopened = module.PurchaseStore(self.store.path)
        self.assertEqual(reopened.household_review()["counts"], {"tulsa":1,"rexburg":0,"unknown":0})
        self.assertEqual(reopened.summary("2026-12"),before)
        result = reopened.set_household_override("walmart","synthetic-1",None,"tulsa")
        self.assertEqual(result["effective_household"],"rexburg")
        self.assertEqual(reopened.household_review()["counts"]["rexburg"],1)

    def test_stale_assignment_and_missing_receipt(self):
        self.store.import_receipt(self.receipt)
        self.store.set_household_override("walmart","synthetic-1","rexburg","unknown")
        with self.assertRaises(ValueError):
            self.store.set_household_override("walmart","synthetic-1","tulsa","unknown")
        with self.assertRaises(ValueError):
            self.store.set_household_override("walmart","missing","tulsa","unknown")
        self.assertEqual(self.store.household_review()["counts"]["rexburg"],1)

    def test_override_isolated_by_retailer_and_deleted_with_receipt(self):
        self.store.import_receipt(self.receipt)
        self.store.import_receipt(dict(self.receipt,retailer="costco"))
        self.store.set_household_override("walmart","synthetic-1","tulsa","unknown")
        self.assertEqual(self.store.household_review()["counts"]["unknown"],1)
        self.store.delete_receipt("walmart","synthetic-1")
        self.store.import_receipt(self.receipt)
        self.assertEqual(self.store.household_review()["counts"], {"tulsa":0,"rexburg":0,"unknown":2})

    def test_predictions_follow_effective_household(self):
        for n,day in enumerate(("01","08","15","22")):
            r=dict(self.receipt,receipt_id=f"weekly-{n}",purchased=f"2026-11-{day}",
                   items=[dict(self.receipt["items"][0],product_id="synthetic-milk")])
            self.store.import_receipt(r)
            self.store.set_household_override("walmart",r["receipt_id"],"tulsa","unknown")
        self.assertEqual(self.store.recommendations("tulsa","2026-11-29")["candidate_count"],1)
        self.assertEqual(self.store.recommendations("rexburg","2026-11-29")["candidate_count"],0)
        self.store.set_household_override("walmart","weekly-0","unknown","tulsa")
        self.assertEqual(self.store.recommendations("tulsa","2026-11-29")["candidate_count"],0)

    def test_legacy_database_migration(self):
        import sqlite3
        with sqlite3.connect(self.store.path) as conn:
            conn.execute("CREATE TABLE receipts (retailer TEXT NOT NULL, receipt_id TEXT NOT NULL, purchased TEXT NOT NULL, total_cents INTEGER NOT NULL, PRIMARY KEY(retailer,receipt_id))")
            conn.execute("INSERT INTO receipts VALUES ('walmart','legacy','2026-12-01',100)")
        self.assertEqual(self.store.household_review()["counts"]["unknown"],1)
        self.store.set_household_override("walmart","legacy","rexburg","unknown")
        self.assertEqual(self.store.summary("2026-12")["monthly_cents"]["walmart"],100)
        self.assertEqual(self.store.household_review()["counts"]["rexburg"],1)

    def test_costco_sync_isolation_and_failure_history(self):
        self.store.record_sync("walmart","ok","2026-12-05T18:00:00+00:00")
        self.store.record_sync("costco","ok","2026-12-05T19:00:00+00:00")
        before=self.store.sync_status()
        self.store.record_sync("costco","failed","2026-12-05T20:00:00+00:00")
        after=self.store.sync_status()
        self.assertEqual(after["walmart"],before["walmart"])
        self.assertEqual(after["costco"]["status"],"failed")
        self.assertEqual(after["costco"]["last_success"],before["costco"]["last_success"])
        self.assertGreater(after["costco"]["last_attempt"],before["costco"]["last_attempt"])
        self.store.record_sync("costco","ok","2026-12-05T21:00:00+00:00")
        recovered=self.store.sync_status()["costco"]
        self.assertEqual(recovered["status"],"ok")
        self.assertEqual(recovered["last_success"],recovered["last_attempt"])

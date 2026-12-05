import unittest
from copy import deepcopy
from connector_lab.costco_saved_export import normalize, preview

class CostcoSavedExportTests(unittest.TestCase):
    def setUp(self):
        self.record = {"transactionBarcode":"0000000012345678","transactionDate":"11/20/2025",
                       "transactionType":"Sales","total":"21.50",
                       "warehouseCity":"Tulsa","warehouseState":"OK",
                       "tenderArray":[{"displayAccountNumber":"SYNTHETIC"}],
                       "itemArray":[{"itemNumber":"00123","itemDescription01":"Fixture item",
                                     "unit":"2","amount":"20.00"}]}
    def test_normalize_and_redact(self):
        result, reason = normalize(self.record)
        self.assertIsNone(reason)
        self.assertEqual(result,{"retailer":"costco","receipt_id":"0000000012345678",
            "purchased":"2025-11-20","total":"21.50","household":"unknown",
            "items":[{"line_id":"1","product":"Fixture item","quantity":"2",
                      "amount":"20.00","product_id":"00123","unit_price":None}]})
        self.assertNotIn("SYNTHETIC", str(result))
    def test_exclusions(self):
        for change, reason in [
            ({"transactionType":"Refund"},"refund"),
            ({"transactionType":"Other"},"unknown_transaction_type"),
            ({"transactionBarcode":12345678},"invalid_header"),
            ({"transactionDate":"02/30/2025"},"invalid_header"),
            ({"total":"-1"},"invalid_header"),
            ({"itemArray":[]},"missing_items"),
            ({"itemArray":[dict(self.record["itemArray"][0],amount="-2.00")]},"financial_adjustment"),
            ({"itemArray":[dict(self.record["itemArray"][0],unit="NaN")]},"invalid_line")]:
            with self.subTest(change=change):
                self.assertEqual(normalize(dict(self.record,**change)),(None,reason))
    def test_preview_no_mutation(self):
        original=deepcopy(self.record)
        stats, receipts=preview([self.record,dict(self.record,transactionType="Refund")])
        self.assertEqual(stats,{"discovered":2,"eligible":1,"exclusions":{"refund":1}})
        self.assertEqual(len(receipts),1)
        self.assertEqual(self.record,original)
        with self.assertRaises(ValueError):
            preview([self.record,self.record])
        with self.assertRaises(ValueError):
            preview({})


    def test_cli_preview_aggregate_only(self):
        import json
        import tempfile
        from pathlib import Path
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipts.json"
            path.write_text(json.dumps([self.record]), encoding="utf-8")
            command = [sys.executable, "-m", "connector_lab.costco_preview", str(path)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            stats = json.loads(result.stdout)
            self.assertEqual(stats["eligible"], 1)
            self.assertEqual(stats["product_lines"], 1)
            self.assertEqual(stats["distinct_product_ids"], 1)
            for secret in ("SYNTHETIC", "Fixture item", "0000000012345678"):
                self.assertNotIn(secret, result.stdout)
            path.write_text(json.dumps([self.record, self.record]), encoding="utf-8")
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("0000000012345678", result.stdout)
            path.write_text(json.dumps([dict(self.record, transactionType="Refund")]), encoding="utf-8")
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)["exclusions"], {"refund":1})

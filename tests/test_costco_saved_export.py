import unittest
from copy import deepcopy
from connector_lab.costco_saved_export import normalize, preview

class CostcoSavedExportTests(unittest.TestCase):
    def setUp(self):
        self.record = {"transactionBarcode":"0000000012345678","transactionDate":"11/20/2025",
                       "transactionType":"Sales","total":"21.50","subTotal":"20.00","taxes":"1.50",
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
                      "amount":"20.00","product_id":"00123","unit_price":"10.00"}]})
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


    def test_exact_discounts_and_financial_reconciliation(self):
        discount={"itemNumber":"98765","itemDescription01":"/ 00123","unit":"-1","amount":"-2.50"}
        record=dict(self.record,total="16.50",subTotal="15.00",
                    itemArray=[self.record["itemArray"][0],discount,discount])
        result, reason=normalize(record)
        self.assertIsNone(reason)
        self.assertEqual(len(result["items"]),1)
        self.assertEqual(result["items"][0]["amount"],"15.00")
        self.assertEqual(result["items"][0]["unit_price"],"7.50")
        self.assertEqual(normalize(dict(record,total="16.51")),(None,"unreconciled_total"))
        self.assertEqual(normalize(dict(record,subTotal="15.01")),(None,"unreconciled_total"))
        for reference, reason in (("/SNAPS","financial_adjustment"),("/99999","unmatched_or_ambiguous_discount")):
            self.assertEqual(normalize(dict(record,itemArray=[self.record["itemArray"][0],
                dict(discount,itemDescription01=reference)])),(None,reason))
        self.assertEqual(normalize(dict(record,itemArray=[self.record["itemArray"][0],
            self.record["itemArray"][0],discount])),(None,"unmatched_or_ambiguous_discount"))
        self.assertEqual(normalize(dict(record,itemArray=[self.record["itemArray"][0],
            dict(discount,amount="-21.00")])),(None,"financial_adjustment"))
        self.assertEqual(normalize(dict(record,itemArray=[self.record["itemArray"][0],
            dict(discount,unit="1")])),(None,"financial_adjustment"))


    def test_actual_export_iso_dates_and_numeric_amounts(self):
        record = dict(self.record, transactionDate="2026-11-21",
                      transactionDateTime="2026-11-21T14:04:00",
                      total=21.5, subTotal=20.0, taxes=1.5,
                      itemArray=[dict(self.record["itemArray"][0], unit=2, amount=20.0)])
        result, reason = normalize(record)
        self.assertIsNone(reason)
        self.assertEqual(result["purchased"], "2026-11-21")
        self.assertEqual(result["total"], "21.50")
        self.assertEqual(result["items"][0]["unit_price"], "10.00")
        for invalid in ("2026-02-30", "2026-11-21T14:04:00", "21/11/2026", None, 20261121):
            self.assertEqual(normalize(dict(record, transactionDate=invalid)), (None, "invalid_header"))
        self.assertEqual(normalize(dict(record, total=21.51)), (None, "unreconciled_total"))


    def test_multi_unit_discount_total_not_multiplied(self):
        item = self.record["itemArray"][0]
        discount = {"itemNumber":"98765","itemDescription01":"/00123","unit":-2,"amount":-8}
        record = dict(self.record, total="13.50", subTotal="12.00", itemArray=[item,discount])
        result, reason = normalize(record)
        self.assertIsNone(reason)
        self.assertEqual(result["items"][0]["amount"],"12.00")
        self.assertEqual(result["items"][0]["unit_price"],"6.00")
        for unit in (-3,-1.5,0,1):
            self.assertEqual(normalize(dict(record,itemArray=[item,dict(discount,unit=unit)])),(None,"financial_adjustment"))
        self.assertEqual(normalize(dict(record,itemArray=[item,discount,dict(discount,unit=-1,amount=-1)])),(None,"financial_adjustment"))


    def test_observed_text_discount_pairs(self):
        for code, label, pid, name, gross, discount, net in (
            ("390189","/POPCORN","1026583","SKINNYPOP 28","13.99","-4.00","9.99"),
            ("361851","/SNAPS","1241841","ORG SNAPEA","9.99","-3.00","6.99"),
        ):
            item = {"itemNumber":pid,"itemDescription01":name,"unit":"1","amount":gross}
            adj = {"itemNumber":code,"itemDescription01":label,"unit":"-1","amount":discount}
            record = dict(self.record, subTotal=net, taxes="0", total=net, itemArray=[item,adj])
            result, reason = normalize(record)
            self.assertIsNone(reason)
            self.assertEqual(result["items"][0]["amount"],net)
            self.assertEqual(result["items"][0]["product_id"],pid)
            for bad in (dict(adj,itemNumber="999999"),dict(adj,itemDescription01="/UNKNOWN")):
                self.assertEqual(normalize(dict(record,itemArray=[item,bad])),(None,"financial_adjustment"))
            self.assertEqual(normalize(dict(record,itemArray=[dict(item,itemDescription01="DIFFERENT"),adj])),(None,"financial_adjustment"))
            self.assertEqual(normalize(dict(record,itemArray=[dict(item,itemNumber="9999"),adj])),(None,"unmatched_or_ambiguous_discount"))
            self.assertEqual(normalize(dict(record,itemArray=[item,item,adj])),(None,"unmatched_or_ambiguous_discount"))
            self.assertEqual(normalize(dict(record,total="99.99")),(None,"unreconciled_total"))

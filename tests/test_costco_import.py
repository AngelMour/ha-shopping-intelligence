import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from connector_lab.costco_import import HomeAssistant, NoRedirect, transfer, main

class FakeHA:
    def __init__(self):
        self.records = {}
        self.calls = []
        self.fail_verify = False
    def call(self, service, data, response=False):
        self.calls.append(service)
        if service == "lookup_receipt":
            record = self.records.get(data["receipt_id"])
            return {"found": record is not None and not self.fail_verify,
                    "purchased": record["purchased"] if record else None}
        if service == "import_receipt":
            r = data["receipt"]
            self.records[r["receipt_id"]] = r.copy()
        else:
            raise AssertionError(service)

class ImportTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"retailer":"costco","receipt_id":str(i),"purchased":"2026-11-21",
                      "household":"unknown","total":"10.00","items":[]} for i in range(3)]
    def test_pilot_then_full_then_replay(self):
        ha = FakeHA()
        self.assertEqual(transfer(ha,self.rows,True),{"selected":1,"existing":0,"imported":1,"verified":1})
        self.assertEqual(transfer(ha,self.rows),{"selected":3,"existing":1,"imported":2,"verified":3})
        self.assertEqual(transfer(ha,self.rows),{"selected":3,"existing":3,"imported":0,"verified":3})
        self.assertEqual(len(ha.records),3)
        self.assertEqual(ha.calls.count("import_receipt"),3)
    def test_conflict_aborts_before_writes(self):
        ha = FakeHA()
        ha.records["2"] = dict(self.rows[2],purchased="2025-01-01")
        with self.assertRaises(ValueError):
            transfer(ha,self.rows)
        self.assertNotIn("import_receipt",ha.calls)
    def test_verification_failure_stops(self):
        ha = FakeHA()
        ha.fail_verify = True
        with self.assertRaises(ValueError):
            transfer(ha,self.rows)
        self.assertEqual(ha.calls.count("import_receipt"),1)
    def test_origin_and_redirect(self):
        for url in ("http://example.invalid","https://u:p@example.invalid",
                    "https://example.invalid/path","https://example.invalid/?x=1",
                    "https://example.invalid/#fragment","https://"):
            with self.assertRaises(ValueError):
                HomeAssistant(url,"fixture")
        with self.assertRaises(ValueError):
            HomeAssistant("https://example.invalid","")
        with self.assertRaises(ValueError):
            NoRedirect().redirect_request(None,None,302,"",{},"https://other.invalid")
    def test_default_preview_no_network(self):
        record={"transactionBarcode":"0000000012345678","transactionDate":"2026-11-21",
                "transactionType":"Sales","total":"10.00","subTotal":"10.00","taxes":"0",
                "itemArray":[{"itemNumber":"123","itemDescription01":"Fixture","unit":"1","amount":"10.00"}]}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"fixture.json"
            path.write_text(json.dumps([record]),encoding="utf-8")
            with patch("sys.argv",["costco_import",str(path)]),patch("connector_lab.costco_import.HomeAssistant") as client:
                self.assertEqual(main(),0)
                client.assert_not_called()
            path.write_text(json.dumps([record,dict(record,transactionType="Refund")]),encoding="utf-8")
            with patch("sys.argv",["costco_import",str(path),"--all"]),patch("connector_lab.costco_import.HomeAssistant") as client:
                self.assertEqual(main(),1)
                client.assert_not_called()

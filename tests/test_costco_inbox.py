import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from connector_lab.costco_inbox import process

class InboxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state.sqlite3"
        self.record = {"transactionBarcode":"0000000012345678","transactionDate":"2026-11-21",
                       "transactionType":"Sales","total":"10.00","subTotal":"10.00","taxes":"0",
                       "itemArray":[{"itemNumber":"123","itemDescription01":"Fixture","unit":"1","amount":"10.00"}]}
    def export(self, suffix="", age=120, records=None):
        path = self.root / ("costco-receipts-2026-11-01_to_12_05_2026"+suffix+".json")
        path.write_text(json.dumps([self.record] if records is None else records),encoding="utf-8")
        os.utime(path,(time.time()-age,time.time()-age))
        return path
    def test_fresh_and_replay(self):
        self.export()
        with patch("connector_lab.costco_inbox.transfer",return_value={"verified":1,"imported":1}) as transfer:
            self.assertEqual(process(self.root,self.state,object())["imported"],1)
            self.export(" (1)")
            result = process(self.root,self.state,object())
            self.assertEqual(result["unchanged"],2)
            self.assertEqual(result["imported"],0)
            self.assertEqual(transfer.call_count,1)
    def test_stale_and_deferred(self):
        self.export(age=49*3600)
        self.export(" (1)",age=10)
        with patch("connector_lab.costco_inbox.transfer") as transfer:
            result=process(self.root,self.state,object())
            self.assertEqual(result["stale"],1)
            self.assertEqual(result["deferred"],1)
            transfer.assert_not_called()
    def test_invalid_no_checkpoint(self):
        self.export(records=[])
        with patch("connector_lab.costco_inbox.transfer") as transfer:
            self.assertEqual(process(self.root,self.state,object())["failed"],1)
            transfer.assert_not_called()
        self.export()
        with patch("connector_lab.costco_inbox.transfer",return_value={"verified":0,"imported":0}):
            self.assertEqual(process(self.root,self.state,object())["failed"],1)
        with patch("connector_lab.costco_inbox.transfer",return_value={"verified":1,"imported":1}):
            self.assertEqual(process(self.root,self.state,object())["processed"],1)
    def test_preview_no_transfer(self):
        self.export()
        with patch("connector_lab.costco_inbox.transfer") as transfer:
            result=process(self.root,":memory:")
            self.assertEqual(result["failed"],0)
            self.assertFalse(self.state.exists())
            transfer.assert_not_called()

    def test_multiple_folders_share_checkpoint(self):
        first = self.export()
        downloads = self.root / "Downloads"
        downloads.mkdir()
        second = downloads / first.name
        second.write_bytes(first.read_bytes())
        os.utime(second,(time.time()-120,time.time()-120))
        (downloads / "unrelated.json").write_text("not a Costco export")
        with patch("connector_lab.costco_inbox.transfer",return_value={"verified":1,"imported":1}) as transfer:
            result = process(self.root,self.state,object(),extra_inboxes=(downloads,))
            self.assertEqual(result["files"],2)
            self.assertEqual(result["processed"],1)
            self.assertEqual(result["unchanged"],1)
            self.assertEqual(result["imported"],1)
            transfer.assert_called_once()
            result = process(self.root,self.state,object(),extra_inboxes=(downloads,self.root))
            self.assertEqual(result["files"],2)
            self.assertEqual(result["unchanged"],2)
            self.assertEqual(transfer.call_count,1)

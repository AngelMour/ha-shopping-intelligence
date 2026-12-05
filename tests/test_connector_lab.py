import unittest
from connector_lab.contracts import Account, Connection, Discovery, Outcome
from connector_lab.fixtures import FixtureAdapter, MemoryCheckpoints, MemorySink
from connector_lab.runner import synchronize

class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.account = Account("walmart", "synthetic-a", "tulsa")
        self.receipt = {"retailer":"walmart", "receipt_id":"synthetic-1",
                        "purchased":"2026-01-01", "total":"2.00", "household":"tulsa",
                        "items":[{"line_id":"1", "product":"Fixture", "quantity":"1", "amount":"2.00"}]}
        self.adapter = FixtureAdapter({"one":self.receipt}, Discovery(("one",), True))
        self.sink, self.cache = MemorySink(), MemoryCheckpoints()

    def run_sync(self):
        return synchronize(self.account, self.adapter, self.sink, self.cache)

    def test_repeat_is_unchanged(self):
        self.assertEqual(self.run_sync().accepted, 1)
        self.assertEqual(self.run_sync().unchanged, 1)
        self.assertEqual(len(self.sink.receipts), 1)

    def test_changed_receipt_is_reaccepted(self):
        self.run_sync()
        self.receipt["total"] = "3.00"
        self.assertEqual(self.run_sync().accepted, 1)

    def test_incomplete_discovery(self):
        self.adapter.discovery = Discovery(("one",), False)
        self.assertEqual(self.run_sync().outcome, Outcome.PARTIAL)

    def test_reconnect(self):
        self.adapter.disconnect(self.account)
        self.assertEqual(self.run_sync().outcome, Outcome.RECONNECT_REQUIRED)
        self.assertFalse(self.sink.receipts)

    def test_failed_acceptance_not_checkpointed(self):
        class Reject:
            def accept(self, receipt):
                raise RuntimeError("Synthetic rejection")
        result = synchronize(self.account, self.adapter, Reject(), self.cache)
        self.assertEqual(result.outcome, Outcome.PARTIAL)
        self.assertIsNone(self.cache.get(self.account, "synthetic-1"))
        self.assertEqual(self.run_sync().accepted, 1)

    def test_conflicting_households(self):
        self.run_sync()
        self.receipt["household"] = "rexburg"
        other = Account("walmart", "synthetic-b", "rexburg")
        result = synchronize(other, self.adapter, self.sink, self.cache)
        self.assertEqual(result.outcome, Outcome.PARTIAL)
        self.assertEqual(self.sink.receipts[("walmart","synthetic-1")]["household"], "tulsa")

    def test_duplicate_identity(self):
        self.adapter.records["two"] = self.receipt
        self.adapter.discovery = Discovery(("one","two"), True)
        self.assertEqual(self.run_sync().outcome, Outcome.PARTIAL)

    def test_account_checkpoint_isolation(self):
        self.run_sync()
        other = Account("walmart", "synthetic-b", "tulsa")
        self.assertIsNone(self.cache.get(other, "synthetic-1"))
        self.assertEqual(synchronize(other, self.adapter, self.sink, self.cache).accepted, 1)
        self.assertEqual(len(self.sink.receipts), 1)

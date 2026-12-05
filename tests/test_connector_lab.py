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

from connector_lab.walmart_saved_export import WalmartSavedExportAdapter, normalize

def walmart_fixture(key="fixture-1", address="Tulsa, OK 74101"):
    return {"orderNumber":key,"orderDate":"2026-01-01",
            "invoice":{"orderNumber":key,"orderStatus":"Delivered","orderTotal":"$2.00",
                       "addressLine":address,"items":[{"productName":"Synthetic item","quantity":1,
                        "price":"2.00","unitPrice":"2.00","usItemId":"fixture-product","deliveryStatus":"Delivered"}]}}

class WalmartAdapterTests(unittest.TestCase):
    def setUp(self):
        self.account = Account("walmart","fixture-account","unknown")
        self.orders = [walmart_fixture()]
    def adapter(self):
        return WalmartSavedExportAdapter(self.account,lambda:Connection.CONNECTED,
                                         lambda offset, limit:self.orders[offset:offset+limit])
    def test_normalized_receipt(self):
        r, reason = normalize(self.orders[0])
        self.assertIsNone(reason)
        self.assertEqual(r["total"],"2.00")
        self.assertEqual(r["household"],"tulsa")
        self.assertEqual(r["items"][0]["product_id"],"fixture-product")
        self.assertNotIn("addressLine",r)
    def test_unknown_stays_unknown(self):
        r, _ = normalize(walmart_fixture(address=""))
        self.assertEqual(r["household"],"unknown")
    def test_rexburg(self):
        r, _ = normalize(walmart_fixture(address="Rexburg, ID 83440"))
        self.assertEqual(r["household"],"rexburg")
    def test_adjusted_invoice_excluded(self):
        self.orders[0]["invoice"]["refund"] = "$1.00"
        self.assertEqual(normalize(self.orders[0])[1],"financial_adjustment")
    def test_missing_invoice_partial(self):
        self.orders.append({"orderNumber":"fixture-2"})
        a=self.adapter()
        result=synchronize(self.account,a,MemorySink(),MemoryCheckpoints())
        self.assertEqual(result.outcome,Outcome.PARTIAL)
        self.assertEqual(result.accepted,1)
        self.assertEqual(a.exclusions,{"missing_invoice":1})
    def test_multiple_pages(self):
        self.orders=[walmart_fixture(str(i)) for i in range(101)]
        result=synchronize(self.account,self.adapter(),MemorySink(),MemoryCheckpoints())
        self.assertEqual(result.outcome,Outcome.COMPLETE)
        self.assertEqual(result.accepted,101)
    def test_repeat_page_rejected(self):
        a=WalmartSavedExportAdapter(self.account,lambda:Connection.CONNECTED,
                                    lambda offset,limit:[walmart_fixture(str(i)) for i in range(50)])
        result=synchronize(self.account,a,MemorySink(),MemoryCheckpoints())
        self.assertEqual(result.outcome,Outcome.TRANSIENT_ERROR)
    def test_disconnect(self):
        a=self.adapter()
        a.disconnect(self.account)
        self.assertEqual(synchronize(self.account,a,MemorySink(),MemoryCheckpoints()).outcome,Outcome.RECONNECT_REQUIRED)

from tempfile import TemporaryDirectory
from connector_lab.state_store import StateStore

class StateStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=StateStore(self.tmp.name)
        self.account=self.store.add_account("walmart","tulsa","Test account")
    def test_restart_persists_account_and_checkpoint(self):
        self.store.put(self.account,"fixture-id","a"*64)
        reopened=StateStore(self.tmp.name)
        self.assertEqual(reopened.get(self.account,"fixture-id"),"a"*64)
        self.assertEqual(reopened.list_accounts()[0]["label"],"Test account")
        self.assertEqual(reopened.list_accounts()[0]["enabled"],0)
    def test_account_isolation(self):
        other=self.store.add_account("walmart","rexburg","Second")
        self.store.put(self.account,"fixture-id","a"*64)
        self.assertIsNone(self.store.get(other,"fixture-id"))
    def test_partial_does_not_replace_success(self):
        self.store.record_attempt(self.account)
        self.store.record_result(self.account,Outcome.COMPLETE)
        first=self.store.list_accounts()[0]["last_success"]
        self.store.record_attempt(self.account)
        self.store.record_result(self.account,Outcome.PARTIAL)
        row=self.store.list_accounts()[0]
        self.assertEqual(row["last_success"],first)
        self.assertEqual(row["outcome"],"partial")
    def test_removal_cascades_checkpoints(self):
        self.store.put(self.account,"fixture-id","b"*64)
        self.store.remove_account(self.account)
        self.assertEqual(self.store.list_accounts(),[])
        with self.store._db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM checkpoints").fetchone()[0],0)
    def test_disabled_by_default_and_toggle(self):
        self.assertEqual(self.store.list_accounts()[0]["enabled"],0)
        self.store.set_enabled(self.account,True)
        self.assertEqual(StateStore(self.tmp.name).list_accounts()[0]["enabled"],1)
    def test_reject_unknown_account(self):
        with self.assertRaises(ValueError):
            self.store.put(Account("walmart","missing","tulsa"),"id","c"*64)
    def test_no_success_on_initial_failure(self):
        self.store.record_attempt(self.account)
        self.store.record_result(self.account,Outcome.RECONNECT_REQUIRED)
        self.assertIsNone(self.store.list_accounts()[0]["last_success"])
    def test_reject_result_without_attempt(self):
        with self.assertRaises(ValueError):
            self.store.record_result(self.account,Outcome.COMPLETE)

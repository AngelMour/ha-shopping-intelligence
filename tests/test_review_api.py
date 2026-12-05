"""Exercise the narrow review endpoint with a temporary receipt store.

Home Assistant's view adapter is stubbed; this is not a live HA HTTP test.
"""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components/shopping_intelligence"

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

database = load("review_test_database", ROOT / "database.py")

class View:
    def json(self, data, status_code=200):
        return types.SimpleNamespace(data=data, status=status_code, headers={})

with patch.dict(sys.modules, {
    "homeassistant": types.ModuleType("homeassistant"),
    "homeassistant.components": types.ModuleType("homeassistant.components"),
    "homeassistant.components.http": types.SimpleNamespace(HomeAssistantView=View),
    "aiohttp": types.SimpleNamespace(web=object()),
}):
    api = load("review_test_api", ROOT / "review_api.py")

class ReviewEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = database.PurchaseStore(str(Path(self.tmp.name) / "receipts.sqlite"))
        self.store.import_receipt(dict(retailer="walmart", receipt_id="synthetic", purchased="2026-12-01",
            total="3.49", items=[dict(line_id="1", product="Milk", quantity="1", amount="3.49")]))
        self.token, fingerprint = api.new_token()
        self.entry = types.SimpleNamespace(options={api.TOKEN_HASH:fingerprint})
        self.coordinator = types.SimpleNamespace(store=self.store, async_request_refresh=AsyncMock())
        self.hass = types.SimpleNamespace(data={api.DOMAIN:{api.ACTIVE:(self.entry,self.coordinator)}},
            async_add_executor_job=self.execute)
        self.view = api.HouseholdReviewView()
        self.review = {"operation":"review","household":"unknown","offset":0,"limit":20}
        self.assignment = {"operation":"assign","retailer":"walmart","receipt_id":"synthetic",
            "household":"tulsa","expected_household":"unknown","confirm":True}

    async def execute(self, fn, *args):
        return fn(*args)

    async def request(self, payload, token=None, length=None, content_type="application/json"):
        raw = json.dumps(payload)
        request = types.SimpleNamespace(app={"hass":self.hass},
            headers={"Authorization":"Bearer "+(self.token if token is None else token)},
            content_type=content_type, content_length=len(raw) if length is None else length,
            json=AsyncMock(return_value=payload))
        return await self.view.post(request)

    async def test_disabled_and_revoked(self):
        self.entry.options.clear()
        self.assertEqual((await self.request(self.review)).status,403)
        self.assertEqual((await self.request(self.assignment)).status,403)
        self.assertEqual(self.store.household_review()["counts"]["unknown"],1)

    async def test_invalid_token_and_rotation(self):
        for invalid in ("", "x"*64, "0"*64):
            self.assertEqual((await self.request(self.review,invalid)).status,403)
        token,fingerprint = api.new_token()
        self.entry.options[api.TOKEN_HASH]=fingerprint
        self.assertEqual((await self.request(self.review)).status,403)
        self.assertEqual((await self.request(self.review,token)).status,200)

    async def test_lifecycle_and_restore(self):
        response=await self.request(self.review)
        self.assertEqual(response.status,200)
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        self.assertEqual(response.data["counts"]["unknown"],1)
        self.assertEqual((await self.request(self.assignment)).status,200)
        self.assertEqual((await self.request(self.assignment)).status,400)
        result=await self.request(dict(self.review,household="tulsa"))
        self.assertTrue(result.data["receipts"][0]["manual_override"])
        self.assertEqual((await self.request(dict(self.assignment,household="restore_source",expected_household="tulsa"))).status,200)
        self.assertEqual(self.store.household_review()["counts"]["unknown"],1)
        self.assertEqual(self.coordinator.async_request_refresh.await_count,2)

    async def test_reject_outside_capability(self):
        for payload in ({"operation":"delete"},dict(self.assignment,confirm=False),
                        dict(self.assignment,confirm=1),dict(self.assignment,retailer="other"),
                        dict(self.assignment,extra="not_allowed"),dict(self.review,limit=101),
                        dict(self.review,offset=-1),dict(self.review,household="other")):
            self.assertEqual((await self.request(payload)).status,400)
        self.assertEqual((await self.request(self.review,length=4097)).status,400)
        self.assertEqual((await self.request(self.review,content_type="text/plain")).status,400)
        self.assertEqual(self.store.household_review()["counts"]["unknown"],1)
        self.coordinator.async_request_refresh.assert_not_awaited()

    async def test_unloaded(self):
        self.hass.data.clear()
        self.assertEqual((await self.request(self.review)).status,503)

    async def test_filters_and_bounded_item_detail(self):
        self.store.import_receipt(dict(retailer="walmart",receipt_id="other",purchased="2026-11-01",
            total="8.00",items=[dict(line_id="1",product="Bread",quantity="2",amount="8.00")]))
        result=await self.request(dict(self.review,filters={"product":"milk","retailer":"walmart",
            "date_from":"2026-12-01","min_cents":349,"max_cents":349}))
        self.assertEqual(result.status,200)
        self.assertEqual(result.data["matched"],1)
        self.assertEqual(result.data["counts"]["unknown"],2)
        self.assertEqual(result.data["receipts"][0]["receipt_id"],"synthetic")
        self.assertEqual(result.data["receipts"][0]["item_count"],1)
        items={"operation":"items","retailer":"walmart","receipt_id":"synthetic","limit":40,"offset":0}
        result=await self.request(items)
        self.assertEqual(result.status,200)
        self.assertEqual(result.data["items"],[{"product":"Milk","quantity":"1","amount_cents":349}])
        self.assertEqual((await self.request(items,token="0"*64)).status,403)
        for invalid in (dict(items,limit=41),dict(items,offset=-1),dict(items,receipt_id="missing"),
                        dict(items,retailer="costco"),dict(items,extra=True),
                        dict(self.review,filters={"product":"x"*101}),
                        dict(self.review,filters={"min_cents":True}),
                        dict(self.review,filters={"date_from":"2026-12-02","date_to":"2026-12-01"})):
            self.assertEqual((await self.request(invalid)).status,400)
        self.coordinator.async_request_refresh.assert_not_awaited()


    async def test_household_suggestions_are_conservative_and_read_only(self):
        # Unequal histories; common products have equal prevalence.
        def add(rid, household, products, retailer="walmart"):
            self.store.import_receipt(dict(retailer=retailer, receipt_id=rid,
                purchased="2026-12-01", total="10.00", household=household,
                items=[dict(line_id=str(i),product="Product "+pid,product_id=pid,
                            quantity="1",amount="1.00") for i,pid in enumerate(products)]))
        for i in range(100):
            add("t"+str(i),"tulsa",["common","t1","t2","t3","t4"] if i<30 else ["common"])
        for i in range(20):
            add("r"+str(i),"rexburg",["common","r1","r2"] if i<6 else ["common"])
        add("candidate-t","unknown",["t1","t2","t3","t4","common"])
        add("candidate-r","unknown",["r1","r2","common"])
        add("conflict","unknown",["t1","t2","r1"])
        add("single","unknown",["t1","t1","t1","common"])
        add("shared","unknown",["common"])
        add("new","unknown",["never-seen",""])
        add("other-retailer","unknown",["t1","t2","t3"],retailer="costco")
        before=self.store.household_review()["counts"]
        result=self.store.household_suggestions(limit=100)
        rows={r["receipt_id"]:r for r in result["suggestions"]}
        self.assertEqual(rows["candidate-t"]["household"],"tulsa")
        self.assertEqual(rows["candidate-t"]["strength"],"stronger")
        self.assertEqual(rows["candidate-r"]["household"],"rexburg")
        self.assertEqual(rows["candidate-r"]["strength"],"moderate")
        self.assertEqual(rows["conflict"]["reason"],"conflicting_history")
        for rid in ("conflict","single","shared","new","other-retailer","synthetic"):
            self.assertIsNone(rows[rid]["household"])
        self.assertEqual(rows["single"]["supporting_products"],1)
        self.assertEqual(rows["other-retailer"]["reason"],"limited_history")
        self.assertEqual(rows["new"]["identified_products"],1)
        self.assertEqual(result["counts"],{"tulsa":1,"rexburg":1,"unknown":6})
        self.assertEqual(self.store.household_review()["counts"],before)
        self.assertEqual(self.store.household_suggestions(limit=1,offset=1)["suggestions"],result["suggestions"][1:2])
        for limit,offset in ((0,0),(101,0),(True,0),(1,-1),(1,100001)):
            with self.assertRaises(ValueError):
                self.store.household_suggestions(limit=limit,offset=offset)
        self.store.set_household_override("walmart","candidate-r","rexburg","unknown")
        after=self.store.household_suggestions(limit=100)
        self.assertNotIn("candidate-r",[r["receipt_id"] for r in after["suggestions"]])
        self.assertEqual(after["total"],result["total"]-1)


    async def test_suggestion_endpoint_and_filtered_review(self):
        suggestion={"operation":"suggestions","limit":20,"offset":0}
        before=self.store.household_review()["counts"]
        result=await self.request(suggestion)
        self.assertEqual(result.status,200)
        self.assertEqual(result.data["counts"],{"unknown":1,"tulsa":0,"rexburg":0})
        self.assertIsNone(result.data["suggestions"][0]["household"])
        self.assertEqual((await self.request(suggestion,token="0"*64)).status,403)
        self.assertEqual((await self.request(dict(suggestion,limit=101))).status,400)
        result=await self.request(dict(self.review,include_suggestions=True,filters={"product":"Milk"}))
        self.assertEqual(result.status,200)
        self.assertEqual(result.data["matched"],1)
        self.assertEqual(result.data["suggestion_counts"]["unknown"],1)
        self.assertEqual(result.data["receipts"][0]["suggestion"]["reason"],"limited_history")
        result=await self.request(dict(self.review,include_suggestions=True,filters={"product":"missing"}))
        self.assertEqual(result.status,200)
        self.assertEqual(result.data["receipts"],[])
        self.assertEqual(result.data["suggestion_counts"]["unknown"],1)
        result=await self.request(dict(self.review,include_suggestions=True,household="tulsa"))
        self.assertEqual(result.status,200)
        self.assertNotIn("suggestion_counts",result.data)
        for invalid in (1,"true",None):
            self.assertEqual((await self.request(dict(self.review,include_suggestions=invalid))).status,400)
        self.assertEqual(self.store.household_review()["counts"],before)
        self.coordinator.async_request_refresh.assert_not_awaited()


    async def test_calibration_holdout_and_read_only_endpoint(self):
        def add(rid, household, ids, retailer="walmart"):
            self.store.import_receipt(dict(retailer=retailer,receipt_id=rid,
                purchased="2026-12-01",total="10.00",household=household,
                items=[dict(line_id=str(i),product="Fixture "+pid,product_id=pid,
                            quantity="1",amount="1.00") for i,pid in enumerate(ids)]))
        # Distinctive products on 12 known receipts per side, each with
        # nine unique products. Relaxing the share increases coverage.
        for h in ("tulsa","rexburg"):
            for i in range(12):
                add(h+str(i),h,[h+"-a",h+"-b"]+[h+str(i)+"-"+str(j) for j in range(9)])
        # Three observations are not enough when one observation is held out.
        for i in range(3):
            add("rare"+str(i),"tulsa",["rare-a","rare-b"])
        add("manual","unknown",["tulsa-a","tulsa-b"])
        self.store.set_household_override("walmart","manual","tulsa","unknown")
        add("unknown-id","unknown",["unseen"])
        before=self.store.household_review()["counts"]
        response=await self.request({"operation":"calibration"})
        self.assertEqual(response.status,200)
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        result=response.data
        self.assertEqual(result["coverage"]["tulsa"],{"receipts":15,"with_product_ids":15})
        self.assertEqual(result["coverage"]["rexburg"],{"receipts":12,"with_product_ids":12})
        self.assertEqual(result["coverage"]["unknown"],{"receipts":2,"with_product_ids":1})
        current=result["metrics"]["current_25pct"]
        candidate=result["metrics"]["candidate_two_distinctive"]
        self.assertEqual(current["tulsa"],{"reference":15,"tulsa":0,"rexburg":0,"abstain":15})
        self.assertEqual(current["rexburg"],{"reference":12,"tulsa":0,"rexburg":0,"abstain":12})
        self.assertEqual(candidate["tulsa"],{"reference":15,"tulsa":12,"rexburg":0,"abstain":3})
        self.assertEqual(candidate["rexburg"],{"reference":12,"tulsa":0,"rexburg":12,"abstain":0})
        self.assertEqual((await self.request({"operation":"calibration"},token="0"*64)).status,403)
        self.assertEqual((await self.request({"operation":"calibration","extra":True})).status,400)
        self.assertEqual(self.store.household_review()["counts"],before)
        self.coordinator.async_request_refresh.assert_not_awaited()


    async def test_tiered_recommendations_keep_stronger_evidence_conservative(self):
        vote=self.store._household_product_vote
        totals={"tulsa":100,"rexburg":20}
        history={pid:(30,0) for pid in ("a","b","c","d")}
        history["r"]=(0,12)
        extras=["new"+str(i) for i in range(20)]
        for ids,expected in ((["a","b"]+extras,"moderate"),
                             (["a","b","c","d"]+extras,"moderate"),
                             (["a","b","c","d"],"stronger")):
            result=vote(ids,history,totals,min_share=0.0)
            self.assertEqual(result["household"],"tulsa")
            self.assertEqual(result["strength"],expected)
        for ids in (["a"],["a","b","r"],["a","a","a"]):
            self.assertIsNone(vote(ids,history,totals,min_share=0.0)["household"])
        self.assertIsNone(vote(["a","b"]+extras,history,totals)["household"])
        # Integration: two recurring products surrounded by unfamiliar products.
        def add(rid,household,ids):
            self.store.import_receipt(dict(retailer="walmart",receipt_id=rid,
                purchased="2026-12-01",total="10.00",household=household,
                items=[dict(line_id=str(i),product=pid,product_id=pid,quantity="1",amount="1.00")
                       for i,pid in enumerate(ids)]))
        for i in range(12):
            add("t"+str(i),"tulsa",["a","b"])
            add("r"+str(i),"rexburg",["r","s"])
        add("wide-basket","unknown",["a","b"]+extras)
        before=self.store.household_review()["counts"]
        report=await self.request({"operation":"suggestions","limit":20,"offset":0})
        self.assertEqual(report.status,200)
        self.assertEqual(report.data["method"],"product_prevalence_v2_tiered")
        row=next(r for r in report.data["suggestions"] if r["receipt_id"]=="wide-basket")
        self.assertEqual((row["household"],row["strength"]),("tulsa","moderate"))
        self.assertEqual(self.store.household_review()["counts"],before)
        self.coordinator.async_request_refresh.assert_not_awaited()

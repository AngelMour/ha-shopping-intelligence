import http.client
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch
import server

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data=patch.object(server,"DATA",Path(self.tmp.name))
        self.data.start()
        self.addCleanup(self.data.stop)
        self.proxy=patch.object(server,"SUPERVISOR","127.0.0.1")
        self.proxy.start()
        self.addCleanup(self.proxy.stop)
        self.http=server.ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
    def stop(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=2)
    def request(self,method="GET",user="fixture-a",fields=None,path="/"):
        conn=http.client.HTTPConnection("127.0.0.1",self.http.server_port,timeout=3)
        headers={"X-Remote-User-Id":user} if user else {}
        body=None
        if fields is not None:
            body=urlencode(fields)
            headers["Content-Type"]="application/x-www-form-urlencoded"
        try:
            conn.request(method,path,body=body,headers=headers)
            r=conn.getresponse()
            return r.status,r.read().decode()
        finally:
            conn.close()
    def add(self,user="fixture-a",label="Synthetic"):
        return self.request("POST",user,{"csrf":server.csrf(user),"action":"add","retailer":"walmart","household":"tulsa","label":label})
    def test_no_user_denied(self):
        self.assertEqual(self.request(user=None)[0],403)
    def test_non_supervisor_denied(self):
        with patch.object(server,"SUPERVISOR","172.30.32.2"):
            self.assertEqual(self.request()[0],403)
    def test_invalid_csrf(self):
        self.assertEqual(self.request("POST",fields={"csrf":"bad","action":"add"})[0],403)
    def test_add_and_user_isolation(self):
        self.assertEqual(self.add()[0],303)
        self.assertIn("Synthetic",self.request()[1])
        self.assertNotIn("Synthetic",self.request(user="fixture-b")[1])
    def test_escaped_label(self):
        self.assertEqual(self.add(label="<script>alert(1)</script>")[0],303)
        self.assertIn("&lt;script&gt;",self.request()[1])
        self.assertNotIn("<script>",self.request()[1])
    def test_confirmed_removal(self):
        self.add()
        row=server.Handler.store(None,"fixture-a").list_accounts()[0]
        fields={"csrf":server.csrf("fixture-a"),"action":"remove","key":row["account_key"]}
        self.assertEqual(self.request("POST",fields=fields)[0],400)
        fields["confirm"]="yes"
        self.assertEqual(self.request("POST",fields=fields)[0],303)
        self.assertNotIn("Synthetic",self.request()[1])

    def test_pairing_http_roundtrip(self):
        import re
        from pairing import proof
        self.add()
        row=server.Handler.store(None,"fixture-a").list_accounts()[0]
        key=row["account_key"]
        fields={"csrf":server.csrf("fixture-a"),"key":key}
        status,body=self.request("POST",fields={**fields,"action":"pair_enroll"})
        self.assertEqual(status,200)
        secret=re.search(r"Enrollment secret: <code>([0-9a-f]{64})</code>",body).group(1)
        self.assertNotIn(secret,self.request()[1])
        status,body=self.request("POST",fields={**fields,"action":"pair_challenge"})
        self.assertEqual(status,200)
        nonce=re.search(r"Challenge: <code>([0-9a-f]{64})</code>",body).group(1)
        response=proof(secret,key,nonce)
        self.assertEqual(self.request("POST",fields={**fields,"action":"pair_verify","response":response})[0],303)
        self.assertEqual(self.request("POST",fields={**fields,"action":"pair_verify","response":response})[0],400)
        self.assertIn("Enrollment: Enrolled",self.request()[1])
        self.assertNotIn("Last proof: Never",self.request()[1])
        self.assertIn("Not connected",self.request()[1])
        self.assertEqual(self.request("POST",fields={**fields,"action":"pair_revoke"})[0],303)
        self.assertIn("Enrollment: Not enrolled",self.request()[1])

    def test_pairing_http_user_and_csrf_isolation(self):
        self.add()
        key=server.Handler.store(None,"fixture-a").list_accounts()[0]["account_key"]
        for action in ("pair_enroll","pair_challenge","pair_verify","pair_revoke"):
            fields={"action":action,"key":key,"csrf":server.csrf("fixture-b")}
            self.assertEqual(self.request("POST",user="fixture-b",fields=fields)[0],400)
            self.assertEqual(self.request("POST",fields=fields)[0],403)

    def test_report_http_roundtrip(self):
        import re, json, time, hmac, hashlib
        from pairing import proof
        self.add()
        key=server.Handler.store(None,"fixture-a").list_accounts()[0]["account_key"]
        fields={"csrf":server.csrf("fixture-a"),"key":key}
        status,body=self.request("POST",fields={**fields,"action":"pair_enroll"})
        self.assertEqual(status,200)
        secret=re.search(r"Enrollment secret: <code>([0-9a-f]{64})</code>",body).group(1)
        status,body=self.request("POST",fields={**fields,"action":"pair_challenge"})
        self.assertEqual(status,200)
        nonce=re.search(r"Challenge: <code>([0-9a-f]{64})</code>",body).group(1)
        self.assertEqual(self.request("POST",fields={**fields,"action":"pair_verify","response":proof(secret,key,nonce)})[0],303)
        payload=json.dumps({"sequence":1,"sent_at":int(time.time()),"outcome":"complete","discovered":5,"accepted":2,"unchanged":3,"failed":0},separators=(",",":"))
        signature=hmac.new(bytes.fromhex(secret),("shopping-intelligence:report:v1:"+key+":"+payload).encode(),hashlib.sha256).hexdigest()
        report={**fields,"action":"report_submit","payload":payload,"signature":signature}
        self.assertEqual(self.request("POST",fields={**report,"csrf":server.csrf("fixture-b")})[0],403)
        self.assertEqual(self.request("POST",user="fixture-b",fields={**report,"csrf":server.csrf("fixture-b")})[0],400)
        self.assertEqual(self.request("POST",fields=report)[0],303)
        body=self.request()[1]
        self.assertIn("Accepted by exporter: 2",body)
        self.assertIn("Not connected",body)
        self.assertNotIn(secret,body)
        self.assertEqual(self.request("POST",fields=report)[0],400)
        self.assertEqual(self.request("POST",fields={**fields,"action":"pair_revoke"})[0],303)
        self.assertNotIn("Accepted by exporter: 2",self.request()[1])


    def test_transport_status_distinguishes_report_history(self):
        from types import SimpleNamespace
        from threading import Event
        from hashlib import sha256
        account=SimpleNamespace(account_key="fixture-key")
        ready=Event()
        ready.set()
        subscriber=SimpleNamespace(owner=sha256(b"fixture-a").hexdigest(),
                                   receiver=SimpleNamespace(bindings={"fixture-key":object()}),
                                   ready=ready)
        with patch.object(server,"MQTT_SUBSCRIBER",subscriber):
            self.assertIn("awaiting signed reports",server.transport_status("fixture-a",account))
            self.assertIn("signed report on record",server.transport_status("fixture-a",account,{"received":1}))
            self.assertIn("not enabled for this account",server.transport_status("fixture-b",account,{"received":1}))
            ready.clear()
            self.assertIn("reconnecting",server.transport_status("fixture-a",account,{"received":1}))

    def test_health_access_and_report_lifecycle(self):
        import json, time, hmac, hashlib
        from types import SimpleNamespace
        from pairing import proof
        from report_receiver import ReportReceiver
        self.add()
        store=server.Handler.store(None,"fixture-a")
        row=store.list_accounts()[0]
        account=server.Account(row["retailer"],row["account_key"],row["household"])
        pairing=server.Pairing(store)
        secret=pairing.enroll(account)
        self.assertTrue(pairing.verify(account,proof(secret,account.account_key,pairing.challenge(account))))
        ready=threading.Event()
        ready.set()
        subscriber=SimpleNamespace(owner=hashlib.sha256(b"fixture-a").hexdigest(),
                                   receiver=ReportReceiver([(account,pairing)]),ready=ready)
        with patch.object(server,"MQTT_SUBSCRIBER",subscriber):
            self.assertEqual(self.request(user=None,path="/health")[0],403)
            with patch.object(server,"SUPERVISOR","172.30.32.2"):
                self.assertEqual(self.request(path="/health")[0],403)
            self.assertEqual(json.loads(self.request(path="/health")[1])["report_status"],"awaiting_report")
            payload=json.dumps({"sequence":1,"sent_at":int(time.time()),"outcome":"complete","discovered":5,"accepted":2,"unchanged":3,"failed":0})
            signature=hmac.new(bytes.fromhex(secret),("shopping-intelligence:report:v1:"+account.account_key+":"+payload).encode(),hashlib.sha256).hexdigest()
            self.assertTrue(pairing.accept_report(account,payload,signature))
            status,body=self.request(path="/health")
            self.assertEqual(status,200)
            health=json.loads(body)
            self.assertEqual(health["report_status"],"accepted")
            self.assertEqual(health["mqtt_status"],"connected")
            self.assertEqual(health["discovered"],5)
            self.assertEqual(health["accepted"],2)
            self.assertEqual(health["unchanged"],3)
            self.assertEqual(health["failed"],0)
            self.assertIsNotNone(health["received_at"])
            for private in (secret,account.account_key,subscriber.owner,signature,"sequence","sent_at"):
                self.assertNotIn(private,body)
            other=json.loads(self.request(user="fixture-b",path="/health")[1])
            self.assertEqual(other["report_status"],"unverified")
            self.assertIsNone(other["received_at"])
            self.assertIsNone(other["discovered"])
            ready.clear()
            health=json.loads(self.request(path="/health")[1])
            self.assertEqual(health["mqtt_status"],"disconnected")
            self.assertEqual(health["report_status"],"accepted")
            self.assertEqual(self.request("POST",path="/health")[0],404)
            pairing.revoke(account)
            health=json.loads(self.request(path="/health")[1])
            self.assertEqual(health["report_status"],"pairing_required")
            self.assertIsNone(health["accepted"])

    def test_review_disabled_by_default(self):
        self.assertEqual(self.request(path="/review")[0],403)
        self.assertNotIn("Review and correct receipt assignments",self.request()[1])

    def test_review_owner_scope_and_assignment(self):
        from household_review import ReviewClient
        from hashlib import sha256
        client=ReviewClient({"review_enabled":True,"review_owner":sha256(b"fixture-a").hexdigest(),
                             "review_url":"https://fixture.invalid","review_token":"a"*64})
        result={"counts":{"unknown":21,"tulsa":0,"rexburg":0},"receipts":[{
            "retailer":"walmart","receipt_id":"synthetic-<script>","purchased":"2026-12-01",
            "total_cents":349,"source_household":"unknown","effective_household":"unknown","manual_override":False}]}
        with patch.object(server,"REVIEW",client),patch.object(client,"call",return_value=result) as call:
            self.assertEqual(self.request(user="fixture-b",path="/review")[0],403)
            self.assertNotIn("Review and correct receipt assignments",self.request(user="fixture-b")[1])
            self.assertIn("Review and correct receipt assignments",self.request()[1])
            status,body=self.request(path="/review")
            self.assertEqual(status,200)
            self.assertIn("<b>21</b>Unassigned",body)
            self.assertIn("Assign Tulsa",body)
            self.assertIn("Assign Rexburg",body)
            self.assertIn("synthetic-&lt;script&gt;",body)
            self.assertNotIn("<script>",body)
            self.assertIn("Next",body)
            self.assertNotIn(client.token,body)
            call.assert_called_with("fixture-a",{"operation":"review","household":"unknown","offset":0,"limit":20,"include_suggestions":True})
            self.assertEqual(self.request(path="/review?household=rexburg&offset=20")[0],200)
            call.assert_called_with("fixture-a",{"operation":"review","household":"rexburg","offset":20,"limit":20})
            fields={"csrf":server.csrf("fixture-a"),"retailer":"walmart","receipt_id":"synthetic-1",
                    "expected_household":"unknown","filter":"unknown","household":"tulsa","confirm":"yes"}
            call.reset_mock()
            self.assertEqual(self.request("POST",user="fixture-b",path="/review",fields=fields)[0],403)
            self.assertEqual(self.request("POST",path="/review",fields={**fields,"csrf":"bad"})[0],403)
            self.assertEqual(self.request("POST",path="/review",fields={**fields,"confirm":"no"})[0],400)
            call.assert_not_called()
            self.assertEqual(self.request("POST",path="/review",fields=fields)[0],303)
            call.assert_called_once_with("fixture-a",{"operation":"assign","retailer":"walmart",
                "receipt_id":"synthetic-1","expected_household":"unknown","household":"tulsa","confirm":True})
            result["receipts"][0].update(manual_override=True,effective_household="tulsa")
            self.assertIn("Restore retailer classification",self.request(path="/review?household=tulsa")[1])
            self.assertEqual(self.request("POST",path="/review",fields={**fields,"expected_household":"tulsa",
                "filter":"tulsa","household":"restore_source"})[0],303)
            self.assertEqual(call.call_args.args[1]["household"],"restore_source")

    def test_review_filters_and_items(self):
        from household_review import ReviewClient
        from hashlib import sha256
        client=ReviewClient({"review_enabled":True,"review_owner":sha256(b"fixture-a").hexdigest(),
                             "review_url":"https://fixture.invalid","review_token":"a"*64})
        result={"counts":{"unknown":71,"tulsa":150,"rexburg":22},"matched":1,"receipts":[]}
        with patch.object(server,"REVIEW",client),patch.object(client,"call",return_value=result) as call:
            status,body=self.request(path="/review?product=milk&retailer=walmart&date_from=2026-01-01&min_amount=3.49")
            self.assertEqual(status,200)
            self.assertIn("1 matching receipts",body)
            self.assertNotIn("Next ›",body)
            call.assert_called_once_with("fixture-a",{"operation":"review","household":"unknown","offset":0,"limit":20,
                "include_suggestions":True,"filters":{"product":"milk","retailer":"walmart","date_from":"2026-01-01","min_cents":349}})
            call.reset_mock()
            self.assertEqual(self.request(path="/review?min_amount=12&max_amount=1")[0],503)
            self.assertEqual(self.request(path="/review?product=a&product=b")[0],503)
            self.assertEqual(self.request(user="fixture-b",path="/review?receipt_id=synthetic&detail_retailer=walmart")[0],403)
            call.assert_not_called()
            call.return_value={"count":41,"items":[{"product":"Milk <script>","quantity":"2","amount_cents":349}]}
            status,body=self.request(path="/review?receipt_id=synthetic&detail_retailer=walmart&product=milk")
            self.assertEqual(status,200)
            self.assertIn("Milk &lt;script&gt;",body)
            self.assertIn("Qty: 2",body)
            self.assertIn("$3.49",body)
            self.assertIn("item_offset=40",body)
            self.assertIn("product=milk",body)
            self.assertNotIn("<script>",body)
            call.assert_called_once_with("fixture-a",{"operation":"items","retailer":"walmart","receipt_id":"synthetic","limit":40,"offset":0})


    def test_review_suggestion_indicators(self):
        from household_review import ReviewClient
        from hashlib import sha256
        client=ReviewClient({"review_enabled":True,"review_owner":sha256(b"fixture-a").hexdigest(),
                             "review_url":"https://fixture.invalid","review_token":"a"*64})
        row={"retailer":"walmart","receipt_id":"synthetic","purchased":"2026-12-01",
             "total_cents":349,"source_household":"unknown","effective_household":"unknown","manual_override":False}
        evidence={"household":"tulsa","strength":"stronger","supporting_products":4,
                  "conflicting_products":0,"matched_products":5,"reason":"product_history"}
        result={"counts":{"unknown":2,"tulsa":10,"rexburg":10},
                "suggestion_counts":{"unknown":1,"tulsa":1,"rexburg":0},"receipts":[
                    dict(row,suggestion=evidence),
                    dict(row,receipt_id="conflict",suggestion=dict(evidence,household=None,
                         strength="insufficient",conflicting_products=1,reason="conflicting_history"))]}
        with patch.object(server,"REVIEW",client),patch.object(client,"call",return_value=result) as call:
            status,body=self.request(path="/review")
            self.assertEqual(status,200)
            for expected in ("Suggested households","Tulsa 1","Insufficient evidence 1","Suggested: Tulsa",
                             "Stronger evidence","4 supporting products","location not verified",
                             "No reliable suggestion","Conflicting household product patterns",
                             "Assign Tulsa","Assign Rexburg"):
                self.assertIn(expected,body)
            self.assertIn('name="confirm" value="yes" required',body)
            self.assertNotIn('name="confirm" value="yes" checked',body)
            call.assert_called_once_with("fixture-a",{"operation":"review","household":"unknown",
                "offset":0,"limit":20,"include_suggestions":True})
            call.reset_mock()
            fields={"csrf":server.csrf("fixture-a"),"retailer":"walmart","receipt_id":"synthetic",
                    "expected_household":"unknown","filter":"unknown","household":"tulsa"}
            self.assertEqual(self.request("POST",path="/review",fields=fields)[0],400)
            call.assert_not_called()
            self.assertEqual(self.request("POST",path="/review",fields=dict(fields,confirm="yes"))[0],303)
            call.assert_called_once_with("fixture-a",{"operation":"assign","retailer":"walmart",
                "receipt_id":"synthetic","expected_household":"unknown","household":"tulsa","confirm":True})


    def test_calibration_report_owner_read_only(self):
        import json
        from hashlib import sha256
        from household_review import ReviewClient
        client=ReviewClient({"review_enabled":True,"review_owner":sha256(b"fixture-a").hexdigest(),
                             "review_url":"https://fixture.invalid","review_token":"a"*64})
        result={"method":"leave_one_receipt_out_v1","metrics":{},"coverage":{}}
        with patch.object(server,"REVIEW",client),patch.object(client,"call",return_value=result) as call:
            self.assertEqual(self.request(user="fixture-b",path="/calibration")[0],403)
            self.assertEqual(self.request(user=None,path="/calibration")[0],403)
            self.assertEqual(self.request("POST",path="/calibration",fields={})[0],404)
            call.assert_not_called()
            status,body=self.request(path="/calibration")
            self.assertEqual(status,200)
            self.assertEqual(json.loads(body),result)
            self.assertNotIn(client.token,body)
            call.assert_called_once_with("fixture-a",{"operation":"calibration"})

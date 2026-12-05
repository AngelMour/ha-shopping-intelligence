import json
import tempfile
import time
import hmac
import hashlib
import unittest
from connector_lab.state_store import StateStore
from pairing import Pairing, proof
from report_receiver import ReportReceiver

class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=StateStore(self.tmp.name+"/a")
        self.other_store=StateStore(self.tmp.name+"/b")
        self.account=self.store.add_account("walmart","tulsa","Fixture A")
        self.other=self.other_store.add_account("walmart","rexburg","Fixture B")
        self.pairing=Pairing(self.store)
        self.other_pairing=Pairing(self.other_store)
        self.secret=self.enroll(self.account,self.pairing)
        self.other_secret=self.enroll(self.other,self.other_pairing)
        self.receiver=ReportReceiver([(self.account,self.pairing),(self.other,self.other_pairing)])
        self.topic="shopping-intelligence/v1/"+self.account.account_key+"/report"
        self.other_topic="shopping-intelligence/v1/"+self.other.account_key+"/report"

    def enroll(self,account,pairing):
        secret=pairing.enroll(account)
        self.assertTrue(pairing.verify(account,proof(secret,account.account_key,pairing.challenge(account))))
        return secret

    def envelope(self,account=None,secret=None,**changes):
        account=account or self.account
        secret=secret or self.secret
        data={"sequence":1,"sent_at":int(time.time()),"outcome":"complete","discovered":5,"accepted":2,"unchanged":3,"failed":0}
        data.update(changes)
        payload=json.dumps(data,separators=(",",":"))
        signature=hmac.new(bytes.fromhex(secret),("shopping-intelligence:report:v1:"+account.account_key+":"+payload).encode(),hashlib.sha256).hexdigest()
        return json.dumps({"payload":payload,"signature":signature}).encode()

    def test_delivery_restart_replay_and_no_import(self):
        raw=self.envelope()
        self.assertTrue(self.receiver.receive(self.topic,raw))
        restarted=ReportReceiver([(self.account,Pairing(self.store))])
        self.assertFalse(restarted.receive(self.topic,raw))
        self.assertTrue(restarted.receive(self.topic,self.envelope(sequence=2)))
        self.assertEqual(self.pairing.latest_report(self.account)["report"]["accepted"],2)
        self.assertIsNone(self.store.list_accounts()[0]["last_success"])

    def test_cross_account(self):
        self.assertFalse(self.receiver.receive(self.other_topic,self.envelope()))
        self.assertIsNone(self.other_pairing.latest_report(self.other))
        self.assertTrue(self.receiver.receive(self.other_topic,self.envelope(self.other,self.other_secret)))
        self.assertIsNone(self.pairing.latest_report(self.account))

    def test_invalid_messages(self):
        forged=json.loads(self.envelope())
        forged["signature"]="0"*64
        for raw in (b"x"*3073,b"\xff",b"[]",b"{}",b'{"payload":1,"signature":2}',json.dumps(forged).encode(),self.envelope(sent_at=int(time.time())-301),self.envelope(accepted=999)):
            with self.subTest(raw=raw[:30]):
                self.assertFalse(self.receiver.receive(self.topic,raw))
        self.assertFalse(self.receiver.receive(self.topic,self.envelope(),retained=True))
        self.assertFalse(self.receiver.receive("unrelated/test",self.envelope()))
        self.assertFalse(self.receiver.receive("shopping-intelligence/v1/"+"0"*32+"/report",self.envelope()))
        self.assertIsNone(self.pairing.latest_report(self.account))

    def test_revocation(self):
        self.pairing.revoke(self.account)
        self.assertFalse(self.receiver.receive(self.topic,self.envelope()))
        self.assertIsNone(self.pairing.latest_report(self.account))

    def test_duplicate_bindings(self):
        with self.assertRaises(ValueError):
            ReportReceiver([(self.account,self.pairing),(self.account,self.pairing)])

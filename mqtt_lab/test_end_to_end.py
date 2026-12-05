"""Disposable broker integration: actual publisher -> receiver -> persistent report."""
import hashlib
import hmac
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import subprocess

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"shopping_intelligence_companion"))
from connector_lab.contracts import Account
from connector_lab.state_store import StateStore
from pairing import Pairing, proof
from report_receiver import ReportReceiver
from mqtt_subscriber import Subscriber
spec=importlib.util.spec_from_file_location("publisher",root/"tools/publish-report.py")
publisher=importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
port,ca=int(sys.argv[1]),sys.argv[2]
# Fixed synthetic account key matches the disposable ACL, never a real account.
key="a"*32
topic="shopping-intelligence/v1/"+key+"/report"

with tempfile.TemporaryDirectory() as folder:
    store=StateStore(folder)
    with store._db() as db:
        db.execute("INSERT INTO accounts(retailer,account_key,household,label) VALUES(?,?,?,?)",("walmart",key,"tulsa","Synthetic MQTT fixture"))
    account=Account("walmart",key,"tulsa")
    pairing=Pairing(store)
    secret=pairing.enroll(account)
    assert pairing.verify(account,proof(secret,key,pairing.challenge(account)))
    receiver=ReportReceiver([(account,pairing)])
    received=threading.Event()
    results=[]
    class RecordingReceiver:
        def receive(self,topic,raw,*,retained=False):
            result=receiver.receive(topic,raw,retained=retained)
            results.append(result)
            received.set()
            return result
    subscriber=Subscriber("localhost",port,ca,"companion","fixture-companion-only",RecordingReceiver())
    try:
        subscriber.start()
        assert subscriber.ready.wait(15),"Subscriber not ready"
        def signed(sequence):
            payload=json.dumps(dict(sequence=sequence,sent_at=int(time.time()),outcome="complete",discovered=5,accepted=2,unchanged=3,failed=0),separators=(",",":"))
            signature=hmac.new(bytes.fromhex(secret),("shopping-intelligence:report:v1:"+key+":"+payload).encode(),hashlib.sha256).hexdigest()
            return payload,signature
        def send(payload,signature,expected):
            received.clear()
            publisher.publish_report("localhost",port,ca,"exporter_a","fixture-a-only",key,payload,signature,require_companion_ack=expected)
            assert received.wait(5),"Report not delivered"
            assert results[-1] is expected,results
        payload,signature=signed(1)
        send(payload,signature,True)
        assert Pairing(store).latest_report(account)["report"]["sequence"]==1
        send(payload,signature,False)
        try:
            publisher.publish_report("localhost",port,ca,"exporter_a","fixture-a-only",key,payload,signature,require_companion_ack=True)
        except RuntimeError as exc:
            assert "acceptance unconfirmed" in str(exc),str(exc)
        else:
            raise AssertionError("Replay incorrectly acknowledged")
        payload2,sig2=signed(2)
        send(payload2,"0"*64,False)
        assert Pairing(store).latest_report(account)["report"]["sequence"]==1
        send(payload2,sig2,True)
        assert Pairing(store).latest_report(account)["report"]["sequence"]==2
        assert store.list_accounts()[0]["last_success"] is None
        # Stop only the disposable CI broker; verify loss and resubscription.
        broker=sys.argv[3]
        subprocess.run(["docker","stop","--time","1",broker],check=True)
        deadline=time.monotonic()+15
        while subscriber.ready.is_set() and time.monotonic()<deadline:
            time.sleep(.1)
        assert not subscriber.ready.is_set(),"Disconnect not detected"
        subprocess.run(["docker","start",broker],check=True)
        assert subscriber.ready.wait(30),"Subscriber did not reconnect"
        send(*signed(3),True)
        assert Pairing(store).latest_report(account)["report"]["sequence"]==3
        pairing.revoke(account)
        send(*signed(4),False)
        assert pairing.latest_report(account) is None
        print("End-to-end TLS publisher, receiver, persistence, replay, forgery and revocation passed")
    finally:
        subscriber.stop()

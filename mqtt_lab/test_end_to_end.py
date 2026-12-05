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
import paho.mqtt.client as mqtt

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"shopping_intelligence_companion"))
from connector_lab.contracts import Account
from connector_lab.state_store import StateStore
from pairing import Pairing, proof
from report_receiver import ReportReceiver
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
    received,ready=threading.Event(),threading.Event()
    results=[]
    def on_message(_c,_u,msg):
        results.append(receiver.receive(msg.topic,msg.payload,retained=msg.retain))
        received.set()
    c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,protocol=mqtt.MQTTv5)
    c.username_pw_set("companion","fixture-companion-only")
    c.tls_set(ca_certs=ca)
    c.on_connect=lambda client,_u,_f,reason,_p: client.subscribe(topic,qos=1) if not reason.is_failure else None
    c.on_subscribe=lambda _c,_u,_m,reasons,_p:ready.set() if not reasons[0].is_failure else None
    c.on_message=on_message
    try:
        c.connect("localhost",port,10)
        c.loop_start()
        assert ready.wait(5),"Subscriber not ready"
        def signed(sequence):
            payload=json.dumps(dict(sequence=sequence,sent_at=int(time.time()),outcome="complete",discovered=5,accepted=2,unchanged=3,failed=0),separators=(",",":"))
            signature=hmac.new(bytes.fromhex(secret),("shopping-intelligence:report:v1:"+key+":"+payload).encode(),hashlib.sha256).hexdigest()
            return payload,signature
        def send(payload,signature,expected):
            received.clear()
            publisher.publish_report("localhost",port,ca,"exporter_a","fixture-a-only",key,payload,signature)
            assert received.wait(5),"Report not delivered"
            assert results[-1] is expected,results
        payload,signature=signed(1)
        send(payload,signature,True)
        assert Pairing(store).latest_report(account)["report"]["sequence"]==1
        send(payload,signature,False)
        payload2,sig2=signed(2)
        send(payload2,"0"*64,False)
        assert Pairing(store).latest_report(account)["report"]["sequence"]==1
        send(payload2,sig2,True)
        assert Pairing(store).latest_report(account)["report"]["sequence"]==2
        assert store.list_accounts()[0]["last_success"] is None
        pairing.revoke(account)
        send(*signed(3),False)
        assert pairing.latest_report(account) is None
        print("End-to-end TLS publisher, receiver, persistence, replay, forgery and revocation passed")
    finally:
        c.disconnect()
        c.loop_stop()

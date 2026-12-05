"""MQTT v5 integration tests against a disposable TLS broker."""
import sys, time, threading
import paho.mqtt.client as mqtt

port, ca = int(sys.argv[1]), sys.argv[2]
base = "shopping-intelligence/v1/"
clients = []

def client(user, password):
    connected = threading.Event()
    result = []
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    clients.append(c)
    if user:
        c.username_pw_set(user, password)
    c.tls_set(ca_certs=ca)
    c.on_connect = lambda _c, _u, _f, reason, _p: (result.append(reason), connected.set())
    for _ in range(30):
        try:
            c.connect("localhost", port, 10)
            break
        except OSError:
            time.sleep(.3)
    else:
        raise AssertionError("Broker did not start")
    c.loop_start()
    assert connected.wait(5), "No CONNACK"
    return c, result[0]

def publish(c, topic, payload):
    event, reasons = threading.Event(), []
    c.on_publish = lambda _c, _u, _m, reason, _p: (reasons.append(reason), event.set())
    c.publish(topic, payload, qos=1, retain=False)
    assert event.wait(5), "No PUBACK"
    return reasons[0]

try:
    anon, reason = client(None, None)
    assert reason.is_failure, "Anonymous connection accepted"
    a, reason = client("exporter_a", "fixture-a-only")
    assert not reason.is_failure
    b, reason = client("exporter_b", "fixture-b-only")
    assert not reason.is_failure
    receiver, reason = client("companion", "fixture-companion-only")
    assert not reason.is_failure
    ready, received = threading.Event(), threading.Event()
    messages = []
    receiver.on_subscribe = lambda _c, _u, _m, reasons, _p: ready.set() if not reasons[0].is_failure else None
    receiver.on_message = lambda _c, _u, m: (messages.append((m.topic, m.payload)), received.set())
    receiver.subscribe(base+"+/report", qos=1)
    assert ready.wait(5)
    assert not publish(a, base+"a/report", b"allowed-a").is_failure
    assert received.wait(5)
    received.clear()
    assert not publish(b, base+"b/report", b"allowed-b").is_failure
    assert received.wait(5)
    assert publish(a, base+"b/report", b"forbidden").is_failure
    assert publish(a, "unrelated/test", b"forbidden").is_failure
    assert publish(receiver, base+"a/report", b"forbidden").is_failure
    leaked = threading.Event()
    a.on_message = lambda *_: leaked.set()
    a.subscribe(base+"b/report", qos=1)
    # Mosquitto may acknowledge the filter but must not deliver forbidden data.
    time.sleep(.5)
    assert not publish(b, base+"b/report", b"private-b").is_failure
    assert not leaked.wait(1)
    assert all(payload != b"forbidden" for _, payload in messages)
    print("TLS, anonymous denial, permitted reports, cross-account and unrelated publish denial, subscriber write denial and read isolation passed")
finally:
    for c in clients:
        c.disconnect()
        c.loop_stop()

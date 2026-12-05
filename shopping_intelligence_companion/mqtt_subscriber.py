"""Opt-in TLS MQTT subscription. No network connection at import time."""
import logging
import hashlib
import ssl
import threading
import paho.mqtt.client as mqtt

LOG=logging.getLogger(__name__)

class Subscriber:
    def __init__(self, host, port, ca, username, password, receiver):
        if not host or not ca or not username or not password or not 1<=port<=65535:
            raise ValueError("Incomplete MQTT configuration")
        self.receiver=receiver
        self.ready=threading.Event()
        self.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,protocol=mqtt.MQTTv5)
        self.client.username_pw_set(username,password)
        self.client.tls_set(ca_certs=ca,cert_reqs=ssl.CERT_REQUIRED)
        self.client.reconnect_delay_set(min_delay=2,max_delay=60)
        self.client.on_connect=self._connected
        self.client.on_subscribe=self._subscribed
        self.client.on_disconnect=self._disconnected
        self.client.on_message=self._message
        self.host,self.port=host,port
        self.started=False

    def _connected(self,client,_userdata,_flags,reason,_properties):
        self.ready.clear()
        if not reason.is_failure:
            client.subscribe("shopping-intelligence/v1/+/report",qos=1)
        else:
            LOG.warning("MQTT connection rejected")

    def _subscribed(self,_client,_userdata,_mid,reasons,_properties):
        if reasons and all(not reason.is_failure for reason in reasons):
            self.ready.set()
        else:
            LOG.warning("MQTT report subscription rejected")

    def _disconnected(self,_client,_userdata,_flags,_reason,_properties):
        self.ready.clear()

    def _message(self,client,_userdata,message):
        try:
            accepted=self.receiver.receive(message.topic,message.payload,retained=message.retain)
            if accepted:
                # Only acknowledge committed, validated reports. ACL restricts the writer.
                digest=hashlib.sha256(message.payload).hexdigest()
                client.publish(message.topic.removesuffix('/report')+'/ack',digest,qos=1,retain=False)
        except Exception:
            # Never include topic, payload, credentials or database paths in logs.
            LOG.warning("MQTT report processing failed")

    def start(self):
        if self.started:
            raise RuntimeError("Subscriber already started")
        self.started=True
        self.client.connect_async(self.host,self.port,keepalive=30)
        self.client.loop_start()

    def stop(self):
        if self.started:
            self.client.disconnect()
            self.client.loop_stop()
            self.started=False
        self.ready.clear()

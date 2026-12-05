"""Publish an already-signed report over verified TLS, with MQTT v5 PUBACK.

Broker acceptance is not companion acceptance. No retailer or HA admin credentials.
"""
import getpass
import hashlib
import json
import re
import sys
import argparse
import threading
import os
from pathlib import Path
import ctypes
from ctypes import wintypes
import paho.mqtt.client as mqtt

def publish_report(host, port, ca, username, password, account_key, payload, signature, *, require_companion_ack=False):
    if not re.fullmatch(r"[0-9a-f]{32}",account_key):
        raise ValueError("Invalid account key")
    if not isinstance(payload,str) or len(payload)>2048 or not re.fullmatch(r"[0-9a-f]{64}",signature):
        raise ValueError("Invalid report envelope")
    raw=json.dumps({"payload":payload,"signature":signature},separators=(",",":")).encode("utf-8")
    if len(raw)>3072:
        raise ValueError("Report envelope too large")
    if not username or not password:
        raise ValueError("Dedicated MQTT credentials required")
    connected, acknowledged=threading.Event(),threading.Event()
    connect_reason, publish_reason=[],[]
    subscribed, accepted=threading.Event(),threading.Event()
    subscription_reason=[]
    ack_topic='shopping-intelligence/v1/'+account_key+'/ack'
    expected=hashlib.sha256(raw).hexdigest().encode('ascii')
    client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,protocol=mqtt.MQTTv5,reconnect_on_failure=False)
    client.username_pw_set(username,password)
    client.tls_set(ca_certs=ca)
    client.connect_timeout=10
    client.on_connect=lambda _c,_u,_f,reason,_p:(connect_reason.append(reason),connected.set())
    client.on_publish=lambda _c,_u,_m,reason,_p:(publish_reason.append(reason),acknowledged.set())
    client.on_subscribe=lambda _c,_u,_m,reasons,_p:(subscription_reason.extend(reasons),subscribed.set())
    def on_message(_c,_u,message):
        if message.topic==ack_topic and not message.retain and message.payload==expected:
            accepted.set()
    client.on_message=on_message
    try:
        client.connect(host,port,keepalive=15)
        client.loop_start()
        if not connected.wait(10) or connect_reason[0].is_failure:
            raise RuntimeError("Broker connection rejected or timed out")
        if require_companion_ack:
            client.subscribe(ack_topic,qos=1)
            if not subscribed.wait(10) or not subscription_reason or any(r.is_failure for r in subscription_reason):
                raise RuntimeError('Companion acknowledgment subscription rejected or timed out')
        result=client.publish("shopping-intelligence/v1/"+account_key+"/report",raw,qos=1,retain=False)
        if result.rc!=mqtt.MQTT_ERR_SUCCESS or not acknowledged.wait(10) or publish_reason[0].is_failure:
            raise RuntimeError("Report publication rejected or timed out")
        if require_companion_ack and not accepted.wait(15):
            raise RuntimeError('Broker acknowledged report; Companion acceptance unconfirmed')
    finally:
        client.disconnect()
        client.loop_stop()

def windows_password(account_key):
    """Decrypt DPAPI CurrentUser data written by ConvertFrom-SecureString."""
    if os.name!="nt" or not re.fullmatch(r"[0-9a-f]{32}",account_key):
        raise ValueError("Windows account-bound credential required")
    path=Path(os.environ["LOCALAPPDATA"])/"ShoppingIntelligence"/"MQTT"/(account_key+".dpapi")
    with path.open("rb") as f:
        raw=f.read(16385)
    if len(raw)>16384:
        raise ValueError("Credential file too large")
    encrypted=bytes.fromhex(raw.decode("ascii").strip())
    class Blob(ctypes.Structure):
        _fields_=[("cbData",wintypes.DWORD),("pbData",ctypes.POINTER(ctypes.c_ubyte))]
    buffer=(ctypes.c_ubyte*len(encrypted)).from_buffer_copy(encrypted)
    source=Blob(len(encrypted),buffer)
    target=Blob()
    crypt=ctypes.WinDLL("crypt32",use_last_error=True)
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    crypt.CryptUnprotectData.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    crypt.CryptUnprotectData.restype=wintypes.BOOL
    kernel.LocalFree.argtypes=[ctypes.c_void_p]
    kernel.LocalFree.restype=ctypes.c_void_p
    if not crypt.CryptUnprotectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        password=ctypes.string_at(target.pbData,target.cbData).decode("utf-16-le")
        if not 32<=len(password)<=128:
            raise ValueError("Invalid dedicated password length")
        return password
    finally:
        ctypes.memset(target.pbData,0,target.cbData)
        kernel.LocalFree(target.pbData)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host",required=True)
    parser.add_argument("--port",type=int,default=8883)
    parser.add_argument("--ca",required=True)
    parser.add_argument("--username",required=True)
    parser.add_argument("--account-key",required=True)
    parser.add_argument("--stored-password",action="store_true",help="Use Windows CurrentUser DPAPI credential")
    parser.add_argument("--require-companion-ack",action="store_true")
    args=parser.parse_args()
    try:
        raw=sys.stdin.buffer.read(4097)
        if len(raw)>4096:
            raise ValueError("Report input too large")
        lines=raw.decode("utf-8-sig").strip().splitlines()
        if len(lines)!=2:
            raise ValueError("Expected signed payload and signature on separate lines")
        password=windows_password(args.account_key) if args.stored_password else getpass.getpass("Dedicated MQTT password: ")
        if args.stored_password and args.username!="exporter_"+args.account_key:
            raise ValueError("Stored password requires matching dedicated exporter identity")
        publish_report(args.host,args.port,args.ca,args.username,password,args.account_key,*lines,require_companion_ack=args.require_companion_ack)
        print("Companion accepted signed report (not receipt import confirmation)." if args.require_companion_ack else "Broker acknowledged report; companion acceptance not yet confirmed.")
        return 0
    except (ValueError,RuntimeError,OSError) as exc:
        print("Publication failed: "+type(exc).__name__,file=sys.stderr)
        return 2

if __name__=="__main__":
    sys.exit(main())

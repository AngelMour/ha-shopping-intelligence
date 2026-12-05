"""Explicit local configuration for report-only transport; disabled by default."""
import json
import re
import os
import ssl
import tempfile
from pathlib import Path
from connector_lab.contracts import Account
from connector_lab.state_store import StateStore
from pairing import Pairing
from report_receiver import ReportReceiver

def build_subscriber(data, options_path=Path("/data/options.json")):
    if not options_path.exists():
        return None
    options=json.loads(options_path.read_text())
    if options.get("mqtt_enabled") is not True:
        return None
    data=Path(data)
    account_key=options["mqtt_account_key"]
    owner=options["mqtt_owner"]
    if not re.fullmatch(r"[0-9a-f]{32}",account_key) or not re.fullmatch(r"[0-9a-f]{64}",owner):
        raise ValueError("Invalid account binding")
    directory=data/owner
    if not (directory/"connector-state.sqlite3").is_file():
        raise ValueError("Account store missing")
    store=StateStore(directory)
    row=next((r for r in store.list_accounts() if r["account_key"]==account_key and r["retailer"]=="walmart"),None)
    if row is None:
        raise ValueError("Account not found")
    account=Account(row["retailer"],row["account_key"],row["household"])
    pairing=Pairing(store)
    if pairing.status(account)["last_verified"] is None:
        raise ValueError("Verified pairing required")
    # Read credentials only from the companion's private data directory.
    private=directory/"mqtt"/account_key
    credentials=json.loads((private/"credentials.json").read_text())
    if credentials["username"]!="companion":
        raise ValueError("Dedicated companion credential required")
    from mqtt_subscriber import Subscriber
    subscriber=Subscriber(options["mqtt_host"],options["mqtt_port"],str(private/"ca.crt"),credentials["username"],credentials["password"],ReportReceiver([(account,pairing)]))
    subscriber.owner=owner
    return subscriber

def save_credentials(data,owner,account_key,password,certificate):
    """Store one account's credentials atomically; never replace existing enrollment."""
    if not re.fullmatch(r"[0-9a-f]{64}",owner) or not re.fullmatch(r"[0-9a-f]{32}",account_key):
        raise ValueError("Invalid binding")
    password=password.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}",password):
        raise ValueError("Invalid password")
    certificate=certificate.replace("\r\n","\n").replace("\r","\n").strip()+"\n"
    if len(certificate)>4096 or not re.fullmatch(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n\r]+-----END CERTIFICATE-----\n",certificate):
        raise ValueError("Invalid CA certificate")
    ssl.create_default_context(cadata=certificate)
    parent=Path(data)/owner/"mqtt"
    parent.mkdir(mode=0o700,exist_ok=True)
    target=parent/account_key
    if target.exists():
        raise ValueError("Credentials already stored")
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage=Path(tmp)/"credential"
        stage.mkdir(mode=0o700)
        for name,value in (("ca.crt",certificate),("credentials.json",json.dumps({"username":"companion","password":password}))):
            fd=os.open(stage/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,"w") as stream:
                stream.write(value)
        os.rename(stage,target)

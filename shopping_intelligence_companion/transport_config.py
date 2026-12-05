"""Explicit local configuration for report-only transport; disabled by default."""
import json
import re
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
    private=data/"mqtt"
    credentials=json.loads((private/"credentials.json").read_text())
    if credentials["username"]!="companion":
        raise ValueError("Dedicated companion credential required")
    from mqtt_subscriber import Subscriber
    subscriber=Subscriber(options["mqtt_host"],options["mqtt_port"],str(private/"ca.crt"),credentials["username"],credentials["password"],ReportReceiver([(account,pairing)]))
    subscriber.owner=owner
    return subscriber

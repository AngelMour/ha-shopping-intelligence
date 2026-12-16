"""Ingress-only account metadata preview. No retailer login, secrets or HA API."""
from hashlib import sha256
from base64 import b64encode
from hmac import compare_digest, digest
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_bytes
from urllib.parse import parse_qs
import os
import ssl
import json
import sqlite3
import tempfile
import threading
from transport_config import build_subscriber, save_credentials
from connector_lab.contracts import Account
from pairing import Pairing
from household_review import ReviewClient, ReviewError, review_page, receipt_page, FILTER_FIELDS, assign
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from connector_lab.state_store import StateStore
from onboarding import onboarding_section

SUPERVISOR = "172.30.32.2"
DATA = Path("/data/companion-preview")
KEY = token_bytes(32)
MQTT_SUBSCRIBER = None
MQTT_CONFIG_ERROR = False
REVIEW = ReviewClient({})
BRAND = b64encode(Path(__file__).with_name("icon.png").read_bytes()).decode("ascii")
RETAILERS = {"walmart":"Walmart","costco":"Costco","sams_club":"Sam's Club"}
HOUSEHOLDS = {"unknown":"Unassigned","tulsa":"Tulsa","rexburg":"Rexburg"}

def csrf(user):
    return digest(KEY,user.encode(),"sha256").hex()

def format_stamp(value):
    if value is None:
        return "Never"
    try:
        zone=ZoneInfo(os.environ.get("TZ","UTC"))
    except (ValueError,ZoneInfoNotFoundError):
        zone=timezone.utc
    return datetime.fromtimestamp(value,zone).strftime("%b %d, %Y · %I:%M %p %Z")

def transport_status(user,account,latest=None):
    # Show connection state only for the bound account and owner.
    subscriber=MQTT_SUBSCRIBER
    if subscriber is None:
        return "Automatic transport is not enabled." if not MQTT_CONFIG_ERROR else "Automatic transport configuration requires attention."
    owner=sha256(user.encode()).hexdigest()
    if getattr(subscriber,"owner",None)!=owner or account.account_key not in subscriber.receiver.bindings:
        return "Automatic transport is not enabled for this account."
    if not subscriber.ready.is_set():
        return "MQTT disconnected · reconnecting."
    return "MQTT connected · signed report on record." if latest else "MQTT connected · awaiting signed reports."


def health_snapshot(user=None, *, local_export=False):
    """Read-only, owner-scoped aggregate telemetry; never expose binding identifiers."""
    subscriber=MQTT_SUBSCRIBER
    result={"schema":1,"mqtt_status":"configuration_error" if MQTT_CONFIG_ERROR else "disabled",
            "report_status":"unverified","received_at":None,"outcome":None,
            "discovered":None,"accepted":None,"unchanged":None,"failed":None}
    if subscriber is None:
        return result
    if not local_export and subscriber.owner!=sha256(user.encode()).hexdigest():
        return result
    result["mqtt_status"]="connected" if subscriber.ready.is_set() else "disconnected"
    bindings=list(subscriber.receiver.bindings.values())
    if len(bindings)!=1:
        return result
    account,pairing=bindings[0]
    try:
        if pairing.status(account)["last_verified"] is None:
            result["report_status"]="pairing_required"
            return result
        latest=pairing.latest_report(account)
    except (ValueError,OSError,sqlite3.Error):
        result["report_status"]="storage_unavailable"
        return result
    if latest is None:
        result["report_status"]="awaiting_report"
        return result
    result["report_status"]="accepted"
    result["received_at"]=datetime.fromtimestamp(latest["received"],timezone.utc).isoformat()
    for field in ("outcome","discovered","accepted","unchanged","failed"):
        result[field]=latest["report"][field]
    return result

def export_health(stop, target, interval=60):
    """Opt-in aggregate snapshot on the HA host share; no credentials or account IDs."""
    target=Path(target)
    while not stop.is_set():
        temp=None
        try:
            snapshot=health_snapshot(local_export=True)
            snapshot["observed_at"]=datetime.now(timezone.utc).isoformat()
            target.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w",dir=target.parent,delete=False) as stream:
                temp=Path(stream.name)
                json.dump(snapshot,stream,separators=(",",":"))
                stream.flush()
                os.fsync(stream.fileno())
            temp.chmod(0o644)
            os.replace(temp,target)
        except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):
            print("Health snapshot unavailable.",flush=True)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        stop.wait(interval)

def page(rows,user,pairing=None):
    token=csrf(user)
    cards=[]
    for row in rows:
        label=escape(row["label"])
        retailer=escape(RETAILERS.get(row["retailer"],row["retailer"]))
        household=escape(HOUSEHOLDS.get(row["household"],row["household"]))
        transport = ""
        setup = """<details><summary>Connection setup</summary><ol><li><a href="https://www.walmart.com/orders" target="_blank" rel="noopener noreferrer">Open Walmart purchase history</a> and sign in on Walmart\'s own website.</li><li>Verify the correct retailer account and complete any security prompts yourself.</li><li>Use your existing local invoice exporter to save receipts, subject to Walmart access requirements.</li></ol><p>Opening Walmart does not authorize this app. No browser session or password is shared. Automatic connection verification is not yet available.</p></details>""" if row["retailer"] == "walmart" else "<p>Connection setup is not available for this retailer yet.</p>"
        if pairing is not None and row["retailer"] == "walmart":
            account=Account(row["retailer"],row["account_key"],row["household"])
            status=pairing.status(account)
            verified=status["last_verified"]
            stamp=format_stamp(verified)
            enrollment_status = "Expired" if status["expired"] else ("Enrolled" if status["enrolled"] else "Not enrolled")
            key=escape(row["account_key"])
            common=f'<input type="hidden" name="csrf" value="{token}"><input type="hidden" name="key" value="{key}">'
            setup+=f'<details><summary>Exporter pairing (experimental)</summary><p>Enrollment: {enrollment_status} · Last proof: {stamp}</p><p>Pairing is a manual proof test, not retailer access or synchronization. Do not share enrollment secrets.</p><form method="post" action="./">{common}<button name="action" value="pair_enroll">{"Rotate enrollment" if status["enrolled"] else "Enroll exporter"}</button></form>'
            if status["enrolled"]:
                setup+=f'<form method="post" action="./">{common}<button name="action" value="pair_challenge">Generate challenge</button></form><form method="post" action="./">{common}<label>Exporter proof<input name="response" maxlength="64" required autocomplete="off"></label><button name="action" value="pair_verify">Verify proof</button></form><form method="post" action="./">{common}<button class="secondary" name="action" value="pair_revoke">Revoke pairing</button></form>'
            setup+="</details>"
            if verified is not None:
                owner=sha256(user.encode()).hexdigest()
                stored=(DATA/owner/"mqtt"/account.account_key/"credentials.json").is_file()
                setup+=f'<details><summary>Secure MQTT setup</summary><p>Account key: <code>{key}</code></p><p>Owner binding: <code>{owner}</code></p>'
                if stored:
                    setup+='<p>Dedicated credentials stored. Activation requires the app configuration and a restart.</p>'
                else:
                    setup+=f'<p>Copy the companion password and CA certificate from the private MQTT setup interface. Do not use retailer credentials.</p><form method="post" action="./">{common}<label>Dedicated companion password<input type="password" name="mqtt_password" maxlength="128" required autocomplete="new-password"></label><label>CA certificate<textarea name="mqtt_ca" maxlength="4096" required autocomplete="off"></textarea></label><button name="action" value="mqtt_import">Store MQTT credentials</button></form>'
                setup+='</details>'
                latest=pairing.latest_report(account)
                transport = f'<p>{escape(transport_status(user,account,latest))}</p>'
                setup+='<details><summary>Exporter reports</summary>'
                if latest:
                    report=latest["report"]
                    received=format_stamp(latest["received"])
                    outcome=escape(report["outcome"])
                    setup+=f'<p>Last signed report: {received}</p><p>Reported outcome: {outcome}</p><p>Discovered: {report["discovered"]} · Accepted by exporter: {report["accepted"]} · Unchanged: {report["unchanged"]} · Failed: {report["failed"]}</p>'
                else:
                    setup+='<p>No signed reports received.</p>'
                setup+=f'<p>Exporter-reported counts are not proof of Home Assistant receipt acceptance. {escape(transport_status(user,account,latest))}</p><form method="post" action="./">{common}<label>Report JSON<textarea name="payload" maxlength="2048" required autocomplete="off"></textarea></label><label>Report signature<input name="signature" maxlength="64" required autocomplete="off"></label><button name="action" value="report_submit">Verify report</button></form></details>'
        cards.append(f"""<article><div><strong>{label}</strong><p>{retailer} · {household}</p>
        <p>Retailer: Not connected · Automatic collection not configured</p>{transport}{setup}</div>
        <form method="post" action="./">
        <input type="hidden" name="csrf" value="{token}">
        <input type="hidden" name="action" value="remove">
        <input type="hidden" name="key" value="{escape(row["account_key"])}">
        <label class="confirm"><input type="checkbox" name="confirm" value="yes" required> Confirm removal</label>
        <button class="secondary">Remove account</button></form></article>""")
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Shopping Intelligence Preview</title><style>
:root{color-scheme:light dark;font:15px system-ui;--muted:#87919d;--border:#7f879544}
body{max-width:760px;margin:0 auto;padding:24px}h1{font-size:25px;margin:0}.brand{display:flex;align-items:center;gap:14px}.brand img{width:64px;height:64px;border-radius:12px}h2{font-size:17px}
p{margin:5px 0;color:var(--muted)}section,article{border:1px solid var(--border);border-radius:14px;padding:16px;margin:12px 0}
article{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px}
label{display:block;margin:12px 0 5px}select,textarea,input:not([type=checkbox]),button{font:inherit;padding:10px;border:1px solid var(--border);border-radius:9px;box-sizing:border-box}
select,textarea,input:not([type=checkbox]){width:100%}textarea{min-height:90px}button{background:#466b36;color:white;cursor:pointer;margin-top:12px}.secondary{background:transparent;color:inherit}.confirm{font-size:12px}
details{margin:12px 0;max-width:480px}summary{cursor:pointer;color:inherit;font-weight:600}a{color:inherit;text-decoration:underline}li{margin:8px 0}.notice{color:var(--muted);font-size:13px}.status{display:inline-block;padding:4px 8px;border:1px solid var(--border);border-radius:12px}
</style></head><body><header class="brand"><img alt="" src="data:image/png;base64,"""+BRAND+""""><div><h1>Shopping Intelligence Companion</h1><p>Development preview</p></div></header>
"""+onboarding_section(rows)+"""
<h2>Retailer accounts</h2>"""+("".join(cards) or "<p>No accounts configured for this Home Assistant user.</p>")+f"""
<section><h2>Add account</h2><form method="post" action="./">
<input type="hidden" name="csrf" value="{token}"><input type="hidden" name="action" value="add">
<label for="retailer">Retailer</label><select id="retailer" name="retailer">
"""+ "".join(f'<option value="{k}">{escape(v)}</option>' for k,v in RETAILERS.items())+"""
</select><label for="label">Account label (not email or password)</label>
<input id="label" name="label" maxlength="80" required placeholder="Household shopping">
<label for="household">Household</label><select id="household" name="household">"""+ "".join(f'<option value="{k}">{escape(v)}</option>' for k,v in HOUSEHOLDS.items())+"""
</select><button>Add account</button></form></section>
<p class="notice">Preview metadata is isolated per Home Assistant user. Removing an account removes preview metadata only; it does not revoke retailer access or delete purchase history.</p></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def send_page(self,status,body):
        body=body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'self'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)
    def identity(self):
        user=self.headers.get("X-Remote-User-Id","")
        if self.client_address[0]!=SUPERVISOR or not user or len(user)>128:
            self.send_page(403,"Access denied")
            return None
        return user
    def store(self,user):
        return StateStore(DATA/sha256(user.encode()).hexdigest())
    def do_GET(self):
        user=self.identity()
        if user is None:return
        if self.path=="/calibration":
            if not REVIEW.allowed(user):
                return self.send_page(403,"Receipt review is disabled or access is denied.")
            try:
                result=REVIEW.call(user,{"operation":"calibration"})
                body=json.dumps(result,separators=(",",":")).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type","application/json; charset=utf-8")
                self.send_header("Cache-Control","no-store")
                self.send_header("X-Content-Type-Options","nosniff")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            except (ReviewError,ValueError,KeyError,TypeError):
                return self.send_page(503,"Calibration unavailable.")
        if self.path.split("?")[0]=="/review":
            if not REVIEW.allowed(user):
                return self.send_page(403,"Receipt review is disabled or access is denied.")
            try:
                params=parse_qs(self.path.partition("?")[2],max_num_fields=11)
                if any(len(v)!=1 for v in params.values()) or set(params)-{"household","offset","receipt_id","detail_retailer","item_offset",*FILTER_FIELDS}:
                    raise ValueError()
                household=params.get("household",["unknown"])[0]
                offset=int(params.get("offset",["0"])[0])
                values={k:v[0] for k,v in params.items()}
                if "receipt_id" in values or "detail_retailer" in values or "item_offset" in values:
                    return self.send_page(200,receipt_page(REVIEW,user,household,offset,values))
                return self.send_page(200,review_page(REVIEW,user,csrf(user),household,offset,values))
            except (ReviewError,ValueError,KeyError,TypeError):
                return self.send_page(503,'Receipt review unavailable. <a href="./">Return to accounts</a>')
        if self.path=="/health":
            body=json.dumps(health_snapshot(user),separators=(",",":")).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.split("?")[0]!="/":
            return self.send_page(404,"Not found")
        store=self.store(user)
        body=page(store.list_accounts(),user,Pairing(store))
        if REVIEW.allowed(user):
            body=body.replace("<h2>Retailer accounts</h2>", '<section><h2>Household review</h2><a href="./review">Review and correct receipt assignments</a></section><h2>Retailer accounts</h2>')
        self.send_page(200,body)
    def do_POST(self):
        user=self.identity()
        if user is None:return
        route=self.path.split("?")[0]
        if route not in ("/","/review"):
            return self.send_page(404,"Not found")
        if route=="/review" and not REVIEW.allowed(user):
            return self.send_page(403,"Access denied")
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=8192 or self.headers.get_content_type()!="application/x-www-form-urlencoded":
                raise ValueError()
            values=parse_qs(self.rfile.read(length).decode("utf-8"),max_num_fields=12,strict_parsing=True)
            if any(len(v)!=1 for v in values.values()):
                raise ValueError()
            fields={k:v[0] for k,v in values.items()}
            if not compare_digest(fields.get("csrf",""),csrf(user)):
                return self.send_page(403,"Invalid request. Reload the page.")
            if route=="/review":
                try:
                    assign(REVIEW,user,fields)
                except (ReviewError,ValueError,KeyError,TypeError):
                    return self.send_page(400,'Correction rejected. <a href="./review">Reload receipt review</a>')
                self.send_response(303)
                self.send_header("Location","./review?household="+fields["filter"])
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                return
            store=self.store(user)
            if fields.get("action")=="add":
                store.add_account(fields["retailer"],fields["household"],fields["label"])
            elif fields.get("action") in {"pair_enroll","pair_challenge","pair_verify","pair_revoke","report_submit","mqtt_import"}:
                row=next((r for r in store.list_accounts() if r["account_key"]==fields.get("key")),None)
                if not row:raise ValueError()
                account=Account(row["retailer"],row["account_key"],row["household"])
                pairing=Pairing(store)
                action=fields["action"]
                if action=="mqtt_import":
                    if account.retailer!="walmart" or pairing.status(account)["last_verified"] is None:
                        raise ValueError()
                    try:
                        save_credentials(DATA,sha256(user.encode()).hexdigest(),account.account_key,fields["mqtt_password"],fields["mqtt_ca"])
                    except ValueError as exc:
                        known={"Invalid binding","Invalid password","Invalid CA certificate","Credentials already stored"}
                        message=str(exc) if str(exc) in known else "Invalid credential format"
                        return self.send_page(400,f'<p>{escape(message)}.</p><a href="./">Return to account</a>')
                    except ssl.SSLError:
                        return self.send_page(400,'<p>CA certificate could not be decoded. Copy the complete certificate.</p><a href="./">Return to account</a>')
                    except OSError:
                        return self.send_page(400,'<p>Private credential storage unavailable.</p><a href="./">Return to account</a>')
                if action=="pair_enroll":
                    secret=pairing.enroll(account)
                    return self.send_page(200,f'<h1>Exporter enrollment</h1><p>Complete the first proof within 15 minutes. Copy the secret into the Windows pairing utility only. Do not screenshot or share it.</p><p>Account key: <code>{escape(account.account_key)}</code></p><p>Enrollment secret: <code>{secret}</code></p><p><a href="./">Return to accounts</a></p>')
                if action=="pair_challenge":
                    try:
                        nonce=pairing.challenge(account)
                    except ValueError:
                        return self.send_page(400,'<p>Enrollment missing or expired. Enroll the exporter again.</p><a href="./">Return to accounts</a>')
                    return self.send_page(200,f'<h1>Five-minute challenge</h1><p>Account key: <code>{escape(account.account_key)}</code></p><p>Challenge: <code>{nonce}</code></p><p><a href="./">Return to accounts to submit proof</a></p>')
                if action=="pair_verify" and not pairing.verify(account,fields.get("response","")):
                    return self.send_page(400,'<p>Proof rejected. Generate a new challenge.</p><a href="./">Return to accounts</a>')
                if action=="pair_revoke":pairing.revoke(account)
                if action=="report_submit" and not pairing.accept_report(account,fields.get("payload",""),fields.get("signature","")):
                    return self.send_page(400,'<p>Report rejected. Check signature, timestamp, enrollment and sequence.</p><a href="./">Return to accounts</a>')
            elif fields.get("action")=="remove" and fields.get("confirm")=="yes":
                row=next((r for r in store.list_accounts() if r["account_key"]==fields.get("key")),None)
                if not row:raise ValueError()
                store.remove_account(Account(row["retailer"],row["account_key"],row["household"]))
            else:raise ValueError()
        except (ValueError,KeyError,TypeError,OSError,ssl.SSLError):
            return self.send_page(400,"Invalid account request. Return to the preview and try again.")
        self.send_response(303)
        self.send_header("Location","./")
        self.send_header("Cache-Control","no-store")
        self.end_headers()

if __name__=="__main__":
    os.umask(0o077)
    DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
    try:
        MQTT_SUBSCRIBER=build_subscriber(DATA)
        if MQTT_SUBSCRIBER is not None:
            MQTT_SUBSCRIBER.start()
    except Exception:
        MQTT_CONFIG_ERROR=True
        if MQTT_SUBSCRIBER is not None:
            MQTT_SUBSCRIBER.stop()
        MQTT_SUBSCRIBER=None
        print("MQTT configuration unavailable; manual interface remains active.",flush=True)
    health_stop=threading.Event()
    health_thread=None
    try:
        options=json.loads(Path("/data/options.json").read_text())
        try:
            REVIEW=ReviewClient(options)
        except (ValueError,TypeError):
            print("Receipt review configuration unavailable.",flush=True)
        if options.get("health_export_enabled") is True:
            health_thread=threading.Thread(target=export_health,args=(health_stop,Path("/share/shopping_intelligence/companion-health.json")),daemon=True)
            health_thread.start()
    except (OSError,ValueError):
        print("Health export configuration unavailable.",flush=True)
    try:
        ThreadingHTTPServer(("0.0.0.0",8099),Handler).serve_forever()
    finally:
        health_stop.set()
        if health_thread is not None:
            health_thread.join(timeout=15)
        if MQTT_SUBSCRIBER is not None:
            MQTT_SUBSCRIBER.stop()


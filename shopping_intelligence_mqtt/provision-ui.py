"""Admin-only ingress provisioning, with no public HTTP port."""
import hashlib
import hmac
import html
import json
import os
from pathlib import Path
from secrets import token_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs
from provision_mqtt import provision

ROOT=Path("/data/provisioned")
KEY=token_bytes(32)
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def user(self):
        user=self.headers.get("X-Remote-User-Id","")
        return user if self.client_address[0]=="172.30.32.2" and 0<len(user)<=128 else None
    def token(self,user):
        return hmac.new(KEY,user.encode(),hashlib.sha256).hexdigest()
    def reply(self,status,body):
        raw=body.encode()
        self.send_response(status)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'none'; form-action 'self'; base-uri 'none'")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Length",str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        user=self.user()
        if not user:
            return self.reply(403,"Access denied")
        if ROOT.exists():
            return self.reply(200,"<h1>MQTT provisioning material exists</h1><p>Broker activation and private credential transfer require the next deployment step. No secrets are displayed.</p>")
        self.reply(200,'<h1>Shopping Intelligence MQTT setup</h1><p>Generate unique local credentials. No MQTT listener will be started in this setup mode.</p><form method="post" action="./"><input type="hidden" name="csrf" value="'+self.token(user)+'"><label>Broker hostname or LAN IP <input name="hostname" maxlength="253" required></label><p><label>Verified exporter account key <input name="account_key" maxlength="32" required></label></p><button>Generate local security material</button></form>')
    def do_POST(self):
        user=self.user()
        if not user:
            return self.reply(403,"Access denied")
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=2048 or self.headers.get_content_type()!="application/x-www-form-urlencoded":
                raise ValueError()
            fields=parse_qs(self.rfile.read(length).decode(),strict_parsing=True,max_num_fields=3)
            if set(fields)!={"csrf","hostname","account_key"} or any(len(v)!=1 for v in fields.values()):
                raise ValueError()
            if not hmac.compare_digest(fields["csrf"][0],self.token(user)):
                return self.reply(403,"Invalid request")
            provision(ROOT,fields["hostname"][0],fields["account_key"][0])
        except Exception:
            return self.reply(400,"Provisioning refused or incomplete. No MQTT listener has been started.")
        self.reply(200,"<h1>Local security material generated</h1><p>MQTT remains disabled. Private credentials have not been exposed.</p>")
if __name__=="__main__":
    os.umask(0o077)
    ThreadingHTTPServer(("0.0.0.0",8099),Handler).serve_forever()

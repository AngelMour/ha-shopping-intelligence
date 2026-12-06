"""Local Costco importer. Default is read-only preview; no credentials in arguments."""
import argparse
import json
import os
import ssl
import time
from urllib.error import HTTPError, URLError
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPSHandler, HTTPRedirectHandler
from .costco_saved_export import preview

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Redirect refused")

class HomeAssistant:
    def __init__(self, base, token):
        u = urlsplit(base)
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ("", "/") or not token:
            raise ValueError("Trusted HTTPS origin and token required")
        self.base = base.rstrip("/")
        self.token = token
        self.opener = build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    def call(self, service, data, response=False):
        attempts = 3 if service == "lookup_receipt" else 1
        for attempt in range(attempts):
            try:
                return self._call(service, data, response)
            except HTTPError as exc:
                code = exc.code
                if attempt + 1 == attempts or code not in (429, 502, 503, 504):
                    raise RuntimeError(f"{service}: HTTP {code}") from None
            except (URLError, TimeoutError, ConnectionError) as exc:
                if attempt + 1 == attempts:
                    raise RuntimeError(f"{service}: connection or TLS failure ({type(exc).__name__})") from None
            except (ValueError, KeyError, TypeError):
                raise RuntimeError(f"{service}: invalid or redirected response") from None
            print(f"{service}: transient failure; retrying read-only request", flush=True)
            time.sleep(2 ** attempt)
    def _call(self, service, data, response=False):
        url = self.base + "/api/services/shopping_intelligence/" + service
        if response:
            url += "?return_response"
        req = Request(url, data=json.dumps(data).encode(), headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"}, method="POST")
        with self.opener.open(req, timeout=30) as reply:
            raw = reply.read(1048577)
            if len(raw) > 1048576:
                raise ValueError("Oversized response")
            result = json.loads(raw)
        return result["service_response"] if response else None

def lookup(client, receipt):
    result = client.call("lookup_receipt", {"retailer":"costco","receipt_id":receipt["receipt_id"]}, True)
    if type(result.get("found")) is not bool:
        raise ValueError("Invalid lookup")
    if result["found"] and result.get("purchased") != receipt["purchased"]:
        raise ValueError("Existing receipt date conflict")
    return result["found"]

def transfer(client, receipts, one=False, progress=lambda message: None, verify_only=False):
    counts = {"selected":0,"existing":0,"imported":0,"verified":0}
    selected = receipts[:1] if one else receipts
    counts["selected"] = len(selected)
    # Check all selected identities before writing.
    existing = []
    for index, r in enumerate(selected, 1):
        progress(f"Checking receipt {index}/{len(selected)}")
        existing.append(lookup(client,r))
    if verify_only:
        counts["existing"] = sum(existing)
        counts["verified"] = sum(existing)
        return counts
    for r, present in zip(selected,existing):
        if present:
            counts["existing"] += 1
        else:
            progress(f"Importing receipt {counts['verified']+1}/{len(selected)}")
            client.call("import_receipt", {"receipt":r})
            counts["imported"] += 1
            if not lookup(client,r):
                raise ValueError("Receipt verification failed")
        counts["verified"] += 1
    return counts

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("export", type=Path)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--one", action="store_true")
    modes.add_argument("--all", action="store_true")
    modes.add_argument("--verify", action="store_true", help="Check existing receipts only; no writes")
    args = p.parse_args()
    try:
        with args.export.open("rb") as f:
            raw = f.read(32*1024*1024+1)
        if len(raw)>32*1024*1024:
            raise ValueError("Oversized export")
        stats, receipts = preview(json.loads(raw))
        print(json.dumps(stats))
        if not receipts or stats["exclusions"]:
            return 1
        if not (args.one or args.all or args.verify):
            print("Preview only; no network or database writes.")
            return 0
        client = HomeAssistant(os.environ.get("SHOPPING_HA_URL",""),os.environ.get("SHOPPING_HA_TOKEN",""))
        counts = transfer(client,receipts,args.one,lambda message: print(message,flush=True),args.verify)
        print(json.dumps(counts))
        if args.verify:
            return 0 if counts["verified"] == counts["selected"] else 1
        if args.all:
            print("Recording Costco sync status", flush=True)
            client.call("record_sync",{"retailer":"costco","status":"ok"})
        return 0
    except RuntimeError as exc:
        print("Import stopped: " + str(exc))
        return 2
    except Exception as exc:
        print("Import stopped: " + type(exc).__name__ + ". No automatic write retry.")
        return 2

if __name__ == "__main__":
    raise SystemExit(main())

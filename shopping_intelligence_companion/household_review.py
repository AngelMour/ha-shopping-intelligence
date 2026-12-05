"""Opt-in local review client and server-rendered receipt list."""
from hashlib import sha256
from hmac import compare_digest
from html import escape
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlencode
import json
import re

HOUSEHOLDS = {"unknown": "Unassigned", "tulsa": "Tulsa", "rexburg": "Rexburg"}
RETAILERS = {"walmart": "Walmart", "costco": "Costco", "sams_club": "Sam's Club"}
PAGE_SIZE = 20


class ReviewError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ReviewClient:
    def __init__(self, options):
        self.owner = options.get("review_owner", "")
        self.token = options.get("review_token", "")
        base = options.get("review_url", "")
        self.enabled = options.get("review_enabled") is True
        self.url = ""
        if not self.enabled:
            return
        parsed = urlsplit(base)
        # Only verified HTTPS endpoints; never forward capability to redirects.
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/")
            or not re.fullmatch(r"[0-9a-f]{64}", self.owner)
            or not re.fullmatch(r"[0-9a-f]{64}", self.token)):
            raise ValueError("Invalid review configuration")
        self.url = base.rstrip("/") + "/api/shopping_intelligence/household_review"

    def allowed(self, user):
        return self.enabled and bool(self.url) and compare_digest(sha256(user.encode()).hexdigest(), self.owner)

    def call(self, user, payload):
        if not self.allowed(user):
            raise ReviewError("Access denied")
        request = Request(self.url, data=json.dumps(payload).encode("utf-8"), method="POST",
                          headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        try:
            with build_opener(NoRedirect()).open(request, timeout=10) as response:
                raw = response.read(262145)
                if len(raw) > 262144:
                    raise ValueError()
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise ValueError()
                return result
        except (OSError, HTTPError, URLError, ValueError):
            raise ReviewError("Review unavailable or assignment changed. Reload and try again.") from None


def review_page(client, user, token, household, offset):
    if household not in HOUSEHOLDS or not 0 <= offset <= 100000:
        raise ValueError()
    result = client.call(user, {"operation": "review", "household": household, "offset": offset, "limit": PAGE_SIZE})
    counts = result["counts"]
    links = " ".join(f'<a href="./review?{urlencode({"household": k})}" aria-current="{"page" if k == household else "false"}">{label} · {int(counts[k])}</a>' for k,label in HOUSEHOLDS.items())
    cards = []
    for row in result["receipts"]:
        retailer = RETAILERS[row["retailer"]]
        receipt = escape(row["receipt_id"], quote=True)
        source = HOUSEHOLDS[row["source_household"]]
        effective = HOUSEHOLDS[row["effective_household"]]
        date = escape(row["purchased"])
        total = int(row["total_cents"]) / 100
        choices = "".join(f'<option value="{k}"{" selected" if k == row["effective_household"] else ""}>{label}</option>' for k,label in HOUSEHOLDS.items())
        if row["manual_override"]:
            choices += '<option value="restore_source">Restore retailer classification</option>'
        cards.append(f"""<article><strong>{escape(retailer)} · {date} · ${total:,.2f}</strong>
<p>Receipt: {receipt} · Source: {source} · Current: {effective}{" · Manual correction" if row["manual_override"] else ""}</p>
<form method="post" action="./review">
<input type="hidden" name="csrf" value="{escape(token,quote=True)}">
<input type="hidden" name="retailer" value="{row["retailer"]}">
<input type="hidden" name="receipt_id" value="{receipt}">
<input type="hidden" name="expected_household" value="{row["effective_household"]}">
<input type="hidden" name="filter" value="{household}">
<label>Household <select name="household">{choices}</select></label>
<label><input type="checkbox" name="confirm" value="yes" required> Confirm correction</label>
<button>Save assignment</button></form></article>""")
    nav = []
    if offset:
        nav.append(f'<a href="./review?{urlencode({"household":household,"offset":max(0,offset-PAGE_SIZE)})}">Previous</a>')
    if offset + PAGE_SIZE < int(counts[household]):
        nav.append(f'<a href="./review?{urlencode({"household":household,"offset":offset+PAGE_SIZE})}">Next</a>')
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Household review</title><style>
:root{color-scheme:light dark;font:15px system-ui;--border:#7f879544}body{max-width:760px;margin:auto;padding:20px}article{border:1px solid var(--border);border-radius:14px;padding:14px;margin:12px 0}nav{display:flex;flex-wrap:wrap;gap:12px}a{color:inherit}a[aria-current=page]{font-weight:bold}label{display:block;margin:10px 0}select,button{font:inherit;padding:8px;border-radius:9px}button{background:#466b36;color:white}p{overflow-wrap:anywhere}
</style></head><body><a href="./">Return to accounts</a><h1>Household review</h1><p>Review the local household purchase history. Leave uncertain receipts unassigned.</p><nav>"""+links+"</nav>"+("".join(cards) or "<p>No receipts in this group on this page.</p>")+"<nav>"+" ".join(nav)+"</nav></body></html>"


def assign(client,user,fields):
    if set(fields) != {"csrf","retailer","receipt_id","expected_household","filter","household","confirm"}:
        raise ValueError()
    if (fields["confirm"] != "yes" or fields["retailer"] not in RETAILERS
        or fields["filter"] not in HOUSEHOLDS or fields["expected_household"] not in HOUSEHOLDS
        or fields["household"] not in (*HOUSEHOLDS,"restore_source")
        or not 1 <= len(fields["receipt_id"]) <= 128):
        raise ValueError()
    return client.call(user, {"operation":"assign", "retailer":fields["retailer"],
        "receipt_id":fields["receipt_id"],"household":fields["household"],
        "expected_household":fields["expected_household"],"confirm":True})

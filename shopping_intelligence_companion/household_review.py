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


FILTER_FIELDS = ("product", "retailer", "date_from", "date_to", "min_amount", "max_amount")


def normalize_filters(values):
    from datetime import date
    from decimal import Decimal, InvalidOperation
    filters = {}
    for key in FILTER_FIELDS:
        value = values.get(key, "").strip()
        if not value:
            continue
        if key == "product":
            if len(value) > 100:
                raise ValueError("Product search is too long")
            filters[key] = value
        elif key == "retailer":
            if value not in RETAILERS:
                raise ValueError("Invalid retailer")
            filters[key] = value
        elif key.startswith("date_"):
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError("Invalid date")
            filters[key] = value
        else:
            if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?",value):
                raise ValueError("Invalid amount")
            amount = int(Decimal(value) * 100)
            if amount > 100000000:
                raise ValueError("Invalid amount")
            filters[key.replace("_amount","_cents")] = amount
    if filters.get("date_from","") > filters.get("date_to","9999-12-31") or filters.get("min_cents",0) > filters.get("max_cents",100000000):
        raise ValueError("Invalid range")
    return filters


def link(params):
    return escape("./review?" + urlencode(params), quote=True)


def document(title, body):
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>"""+escape(title)+"""</title><style>
:root{color-scheme:light dark;font:14px system-ui;--border:#82889255;--muted:GrayText;--panel:light-dark(#f5f6f8,#1c1d20);--green:light-dark(#d9eee0,#254c3a);--green-ink:light-dark(#175e38,#b3e4c4);--blue:light-dark(#dceafa,#263f5c);--blue-ink:light-dark(#214d86,#b0d3ff)}
*{box-sizing:border-box}body{max-width:760px;margin:auto;padding:12px}h1{font-size:23px;margin:10px 0}p{margin:6px 0;overflow-wrap:anywhere}a{color:inherit}small,.muted{color:var(--muted);font-size:12px}nav.tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:14px 0}nav.tabs a{padding:9px 4px;border:1px solid var(--border);border-radius:12px;text-decoration:none;text-align:center;background:var(--panel)}nav.tabs b{display:block;font-size:22px}nav.tabs a[aria-current=page]{border-color:#cd9a42;box-shadow:inset 0 0 0 1px #cd9a42}
article{border:1px solid var(--border);border-radius:13px;padding:12px;margin:8px 0;background:var(--panel)}.head{display:flex;align-items:center;gap:8px;justify-content:space-between}.retailer{font-weight:650}.amount{font-size:19px;font-weight:700;white-space:nowrap}.date{font-size:12px;color:var(--muted)}.detail{display:block;padding:8px 0;color:inherit;text-decoration:none;border-bottom:1px solid var(--border);font-size:13px}.detail span{float:right}.actions{display:flex;gap:6px;flex-wrap:wrap}.actions button{flex:1 1 110px}.confirm{display:flex;gap:7px;align-items:center;font-size:12px;margin:7px 0}.confirm input{width:16px;height:16px;margin:0}.tulsa{background:var(--green);color:var(--green-ink)}.rexburg{background:var(--blue);color:var(--blue-ink)}button,input,select{font:inherit;border:1px solid var(--border);border-radius:8px;padding:8px;color:inherit;min-width:0}button{cursor:pointer;font-weight:600;min-height:36px}input[type=search]{width:100%;margin:5px 0}.filters{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:8px 0}.filters label{display:flex;flex-direction:column;gap:3px;font-size:12px}.wide{grid-column:1/-1}details{margin:5px 0}summary{cursor:pointer;font-size:13px}.nav{display:flex;justify-content:space-between;gap:8px;margin:14px 0}.item{display:flex;gap:12px;justify-content:space-between;border-bottom:1px solid var(--border);padding:10px 0}.item strong{overflow-wrap:anywhere}.item .amount{font-size:14px}.suggestion-summary,.suggestion{border:1px solid var(--border);border-radius:9px;padding:8px;margin:7px 0;font-size:12px}.suggestion.tulsa,.suggestion.rexburg{border-color:currentColor}.suggestion strong{font-size:13px}.meta{overflow-wrap:anywhere}.tools{display:flex;gap:8px;align-items:center}
</style></head><body>"""+body+"</body></html>"


def suggestion_markup(evidence):
    if not isinstance(evidence,dict):
        return ""
    household = evidence.get("household")
    support = int(evidence.get("supporting_products",0))
    conflict = int(evidence.get("conflicting_products",0))
    matched = int(evidence.get("matched_products",0))
    if household in ("tulsa","rexburg") and evidence.get("strength") in ("moderate","stronger"):
        strength = "Stronger" if evidence["strength"] == "stronger" else "Moderate"
        return f'<div class="suggestion {household}"><strong>Suggested: {HOUSEHOLDS[household]}</strong> · {strength} evidence<p>{support} supporting products · {matched} matched historical products</p><small>Product history only; location not verified.</small></div>'
    reasons = {"limited_history":"Not enough classified purchase history",
               "conflicting_history":"Conflicting household product patterns",
               "limited_evidence":"Not enough distinctive products"}
    reason = reasons.get(evidence.get("reason"),"Insufficient evidence")
    return f'<div class="suggestion"><strong>No reliable suggestion</strong><p>{reason} · {support} supporting · {conflict} conflicting</p></div>'


def review_page(client, user, token, household, offset, values=None):
    if household not in HOUSEHOLDS or not 0 <= offset <= 100000:
        raise ValueError()
    values = values or {}
    filters = normalize_filters(values)
    query = {k: values[k] for k in FILTER_FIELDS if values.get(k,"").strip()}
    payload = {"operation":"review","household":household,"offset":offset,"limit":PAGE_SIZE}
    if filters:
        payload["filters"] = filters
    if household == "unknown":
        payload["include_suggestions"] = True
    result = client.call(user,payload)
    counts = result["counts"]
    matched = int(result.get("matched",counts[household]))
    links = " ".join(f'<a href="{link(dict(query,household=k))}" aria-current="{"page" if k == household else "false"}"><b>{int(counts[k])}</b>{label}<span class="muted" style="display:none"> · {int(counts[k])}</span></a>' for k,label in HOUSEHOLDS.items())
    def v(key):
        return escape(values.get(key,""),quote=True)
    retailers = '<option value="">All retailers</option>'+"".join(f'<option value="{k}"{" selected" if values.get("retailer")==k else ""}>{escape(label)}</option>' for k,label in RETAILERS.items())
    search = f"""<form method="get" action="./review"><input type="hidden" name="household" value="{household}">
<input type="search" name="product" maxlength="100" value="{v("product")}" placeholder="Search purchased products..." aria-label="Search purchased products">
<details{" open" if any(query.get(k) for k in FILTER_FIELDS[1:]) else ""}><summary>More filters</summary><div class="filters">
<label class="wide">Retailer<select name="retailer">{retailers}</select></label>
<label>From date<input type="date" name="date_from" value="{v("date_from")}"></label><label>To date<input type="date" name="date_to" value="{v("date_to")}"></label>
<label>Min total ($)<input type="number" step=".01" min="0" max="1000000" name="min_amount" value="{v("min_amount")}"></label>
<label>Max total ($)<input type="number" step=".01" min="0" max="1000000" name="max_amount" value="{v("max_amount")}"></label></div></details>
<div class="tools"><button>Search</button><a href="{link({"household":household})}">Clear filters</a><small>{matched} matching receipts</small></div></form>"""
    summary = ""
    if household == "unknown" and "suggestion_counts" in result:
        sc = result["suggestion_counts"]
        summary = f'<div class="suggestion-summary"><strong>Suggested households</strong><p>Tulsa {int(sc["tulsa"])} · Rexburg {int(sc["rexburg"])} · Insufficient evidence {int(sc["unknown"])}</p><small>Entire unassigned history. Product patterns only; verify before assigning.</small></div>'
    cards = []
    for row in result["receipts"]:
        retailer = RETAILERS[row["retailer"]]
        receipt = escape(row["receipt_id"],quote=True)
        source = HOUSEHOLDS[row["source_household"]]
        effective = HOUSEHOLDS[row["effective_household"]]
        date = escape(row["purchased"])
        total = int(row["total_cents"]) / 100
        actions = "".join(f'<button type="submit" class="{k}" name="household" value="{k}">{"Assign " if k != "unknown" else "Mark "}{label}</button>' for k,label in HOUSEHOLDS.items() if k != row["effective_household"])
        if row["manual_override"]:
            actions += '<button type="submit" name="household" value="restore_source">Restore retailer classification</button>'
        details_url = link(dict(query, household=household, offset=offset, receipt_id=row["receipt_id"], detail_retailer=row["retailer"]))
        item_count = row.get("item_count")
        item_label = f" · {int(item_count)} items" if item_count is not None else ""
        status = f"Source: {source} · Current: {effective}" if row["manual_override"] or source != effective else effective
        suggestion = suggestion_markup(row.get("suggestion")) if row["effective_household"] == "unknown" else ""
        cards.append(f"""<article><div class="head"><div><div class="retailer">{escape(retailer)}</div><div class="date">{date}{item_label}</div></div><div class="amount">${total:,.2f}</div></div>
<a class="detail" href="{details_url}">View purchased items <span>›</span></a><p class="muted meta">{status}{" · Manual correction" if row["manual_override"] else ""}</p>
{suggestion}<details><summary>Receipt ID</summary><p class="meta">{receipt}</p></details>
<form method="post" action="./review">
<input type="hidden" name="csrf" value="{escape(token,quote=True)}">
<input type="hidden" name="retailer" value="{row["retailer"]}">
<input type="hidden" name="receipt_id" value="{receipt}">
<input type="hidden" name="expected_household" value="{row["effective_household"]}">
<input type="hidden" name="filter" value="{household}">
<label class="confirm"><input type="checkbox" name="confirm" value="yes" required> Confirm correction</label><div class="actions">{actions}</div></form></article>""")
    nav=[]
    if offset:
        nav.append(f'<a href="{link(dict(query,household=household,offset=max(0,offset-PAGE_SIZE)))}">‹ Previous</a>')
    if offset+PAGE_SIZE<matched:
        nav.append(f'<a href="{link(dict(query,household=household,offset=offset+PAGE_SIZE))}">Next ›</a>')
    return document("Household review",'<a href="./">‹ Accounts</a><h1>Household review</h1><p class="muted">Leave uncertain receipts unassigned.</p><nav class="tabs">'+links+"</nav>"+summary+search+("".join(cards) or "<p>No matching receipts.</p>")+'<nav class="nav">'+" ".join(nav)+"</nav>")


def receipt_page(client,user,household,offset,values):
    if household not in HOUSEHOLDS or not 0 <= offset <= 100000:
        raise ValueError()
    normalize_filters(values)
    retailer=values["detail_retailer"]
    receipt_id=values["receipt_id"]
    item_offset=int(values.get("item_offset","0"))
    if retailer not in RETAILERS or not 1<=len(receipt_id)<=128 or not 0<=item_offset<=100000:
        raise ValueError()
    query={k:values[k] for k in FILTER_FIELDS if values.get(k,"").strip()}
    back=link(dict(query,household=household,offset=offset))
    result=client.call(user,{"operation":"items","retailer":retailer,"receipt_id":receipt_id,"limit":40,"offset":item_offset})
    items="".join(f'<div class="item"><div><strong>{escape(item["product"])}</strong><p class="muted">Qty: {escape(item["quantity"])}</p></div><span class="amount">${int(item["amount_cents"])/100:,.2f}</span></div>' for item in result["items"])
    nav=[]
    params=dict(query,household=household,offset=offset,detail_retailer=retailer,receipt_id=receipt_id)
    if item_offset:
        nav.append(f'<a href="{link(dict(params,item_offset=max(0,item_offset-40)))}">‹ Previous</a>')
    if item_offset+40<int(result["count"]):
        nav.append(f'<a href="{link(dict(params,item_offset=item_offset+40))}">Next ›</a>')
    return document("Purchased items",f'<a href="{back}">‹ Household review</a><h1>Purchased items</h1><p>{escape(RETAILERS[retailer])} · {int(result["count"])} item lines</p><p class="muted meta">Receipt: {escape(receipt_id)}</p>'+items+'<nav class="nav">'+" ".join(nav)+"</nav>")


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

"""Read-only Walmart saved-invoice adapter, using an injected local export transport.

No credentials, network client, retailer sign-in, or production database access.
The transport supplies already-authorized export pages and reports its connection
state; this adapter does not equate an exporter connection with retailer login.
"""
from collections.abc import Callable, Mapping
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from datetime import date
import re
from .contracts import Account, Capabilities, Connection, Discovery

def money(value):
    text = str(value if value is not None else "").strip().replace("$", "").replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", text):
        raise ValueError("Invalid amount")
    return format(Decimal(text), ".2f")

def normalize(order):
    """Mirror conservative Windows bridge eligibility; return (receipt, reason)."""
    i = order.get("invoice")
    if not isinstance(i, Mapping) or not isinstance(i.get("items"), list):
        return None, "missing_invoice"
    s = order.get("summary") or {}
    status = str(i.get("orderStatus") or s.get("status") or "")
    instore = i.get("isInStore") is True
    if not re.search(r"delivered|picked up|in.store|partially cancel", status, re.I) and not instore:
        return None, "order_status"
    refund = str(i.get("refund") or "").strip()
    if re.search(r"refund|return", status, re.I) or (refund and not re.fullmatch(r"\$?0(?:\.00)?", refund)) or i.get("financialAdjustments"):
        return None, "financial_adjustment"
    try:
        purchased = date.fromisoformat(str(order.get("orderDate") or s.get("orderDate") or "")[:10]).isoformat()
        rid = str(i.get("orderNumber") or order.get("orderNumber") or "")
        total = money(i.get("orderTotal"))
        if not rid:
            raise ValueError()
    except (ValueError, TypeError, InvalidOperation):
        return None, "invalid_header"
    items = []
    for idx, p in enumerate(i["items"], 1):
        status = str(p.get("deliveryStatus") or "")
        if re.search(r"cancel|refund|return|not fulfilled|unavailable", status, re.I):
            continue
        if not re.search(r"delivered|picked up|in.store", status, re.I) and not instore:
            return None, "unknown_line_status"
        try:
            qty = Decimal(str(p.get("quantity")))
            if not qty.is_finite() or qty <= 0 or not p.get("productName"):
                raise ValueError()
            amount = money(p.get("price"))
        except (ValueError, TypeError, InvalidOperation):
            return None, "invalid_line"
        try:
            unit = money(p.get("unitPrice"))
        except (ValueError, InvalidOperation):
            unit = None
        items.append({"line_id": str(idx), "product": p["productName"],
                      "quantity": format(qty.normalize(), "f"), "amount": amount,
                      "product_id": str(p.get("usItemId") or ""), "unit_price": unit})
    if not items:
        return None, "empty_invoice"
    address = str(i.get("addressLine") or i.get("address") or "")
    tulsa = bool(re.search(r"\bTulsa\s*,?\s*(?:OK|Oklahoma)\s+741\d{2}\b", address, re.I))
    rexburg = bool(re.search(r"\bRexburg\s*,?\s*(?:ID|Idaho)\s+83440\b", address, re.I))
    household = "unknown" if tulsa == rexburg else ("tulsa" if tulsa else "rexburg")
    return {"retailer":"walmart", "receipt_id":rid, "purchased":purchased,
            "total":total, "household":household, "items":items}, None

class WalmartSavedExportAdapter:
    retailer = "walmart"
    capabilities = Capabilities(itemized_receipts=True)
    def __init__(self, account: Account, connection: Callable, export_page: Callable):
        if account.retailer != self.retailer:
            raise ValueError("Wrong retailer")
        self.account, self.connection, self.export_page = account, connection, export_page
        self.records = {}
        self.exclusions = {}
        self.disconnected = False
    def _check(self, account):
        if account != self.account:
            raise ValueError("Adapter belongs to another account")
    def status(self, account):
        self._check(account)
        return Connection.RECONNECT_REQUIRED if self.disconnected else self.connection()
    def begin_authorization(self, account):
        self._check(account)
        return Connection.UNSUPPORTED
    def discover(self, account):
        self._check(account)
        if self.status(account) != Connection.CONNECTED:
            raise RuntimeError("Exporter disconnected")
        self.records, self.exclusions = {}, {}
        complete = False
        raw_seen = set()
        for offset in range(0, 10000, 50):
            page = self.export_page(offset, 50)
            if not isinstance(page, list) or len(page) > 50:
                raise ValueError("Invalid export page")
            for order in page:
                if not isinstance(order, Mapping):
                    raise ValueError("Invalid export record")
                raw_id = str((order.get("invoice") or {}).get("orderNumber") or order.get("orderNumber") or "")
                if not raw_id or raw_id in raw_seen:
                    raise ValueError("Missing or repeated export identity")
                raw_seen.add(raw_id)
                receipt, reason = normalize(order)
                if reason:
                    self.exclusions[reason] = self.exclusions.get(reason, 0) + 1
                else:
                    self.records[receipt["receipt_id"]] = receipt
            if len(page) < 50:
                complete = True
                break
        # Missing/invalid invoices cannot be counted as a fully verified import.
        uncertain = {"missing_invoice", "invalid_header", "invalid_line", "unknown_line_status", "empty_invoice"}
        return Discovery(tuple(self.records), complete and not uncertain.intersection(self.exclusions))
    def receipt(self, account, order_key):
        self._check(account)
        return deepcopy(self.records[order_key])
    def disconnect(self, account):
        self._check(account)
        self.disconnected = True
        self.records.clear()
        self.exclusions.clear()

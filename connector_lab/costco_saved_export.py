"""Offline warehouse export normalization; no login or network access.

Schema reference: harrykhh/Costco-Receipt-Downloader at de1c6261.
Only positive, completed sales are eligible. Financial adjustments need
separate reconciliation before they can be used for replenishment.
"""
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
from .walmart_saved_export import money

def normalize(record):
    if not isinstance(record, Mapping):
        return None, "invalid_record"
    kind = str(record.get("transactionType") or "").strip().lower()
    if kind in ("refund", "return"):
        return None, "refund"
    if kind not in ("sales", "sale"):
        return None, "unknown_transaction_type"
    try:
        rid = record.get("transactionBarcode")
        if not isinstance(rid, str) or not re.fullmatch(r"[0-9]{8,64}", rid):
            raise ValueError()
        raw_date = record.get("transactionDate")
        purchased = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
        total = money(record.get("total"))
        if Decimal(total) <= 0:
            raise ValueError()
    except (TypeError, ValueError, InvalidOperation):
        return None, "invalid_header"
    lines = record.get("itemArray")
    if not isinstance(lines, list) or not lines:
        return None, "missing_items"
    items = []
    for index, line in enumerate(lines, 1):
        try:
            if not isinstance(line, Mapping):
                raise ValueError()
            amount = Decimal(str(line.get("amount")))
            if not amount.is_finite():
                raise ValueError()
            if amount < 0:
                return None, "financial_adjustment"
            amount = money(line.get("amount"))
            qty = Decimal(str(line.get("unit")))
            pid = line.get("itemNumber")
            name = line.get("itemDescription01")
            if not qty.is_finite() or qty <= 0 or not isinstance(pid, str) or not re.fullmatch(r"[0-9]{1,32}", pid) or not isinstance(name, str) or not name.strip():
                raise ValueError()
        except (TypeError, ValueError, InvalidOperation):
            return None, "invalid_line"
        items.append({"line_id":str(index),"product":name.strip(),"quantity":format(qty.normalize(),"f"),"amount":amount,"product_id":pid,"unit_price":None})
    return {"retailer":"costco","receipt_id":rid,"purchased":purchased,"total":total,"household":"unknown","items":items}, None

def preview(records):
    if not isinstance(records, list):
        raise ValueError("Expected receipt array")
    receipts, exclusions = [], {}
    seen = set()
    for record in records:
        receipt, reason = normalize(record)
        if receipt:
            rid = receipt["receipt_id"]
            if rid in seen:
                raise ValueError("Repeated receipt identity; verify source export")
            seen.add(rid)
            receipts.append(receipt)
        else:
            exclusions[reason] = exclusions.get(reason, 0) + 1
    return {"discovered":len(records),"eligible":len(receipts),"exclusions":exclusions}, receipts

"""Offline warehouse export normalization; no login or network access.

Schema reference: harrykhh/Costco-Receipt-Downloader at de1c6261.
Only completed sales with fully reconciled totals are eligible.
Unverified financial adjustments are excluded.
"""
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from .walmart_saved_export import money

# Narrow mappings from observed receipt line pairs. Require code, reference,
# target ID and exact target description; never use fuzzy name matching.
TEXT_DISCOUNTS = {
    ("390189", "/POPCORN"): ("1026583", "SKINNYPOP 28"),
    ("361851", "/SNAPS"): ("1241841", "ORG SNAPEA"),
}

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
        if not isinstance(raw_date, str):
            raise ValueError()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_date):
            purchased = datetime.strptime(raw_date, "%Y-%m-%d").date().isoformat()
        elif re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", raw_date):
            purchased = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
        else:
            raise ValueError()
        total = money(record.get("total"))
        subtotal = Decimal(money(record.get("subTotal")))
        tax = Decimal(money(record.get("taxes")))
        if Decimal(total) <= 0:
            raise ValueError()
    except (TypeError, ValueError, InvalidOperation):
        return None, "invalid_header"
    lines = record.get("itemArray")
    if not isinstance(lines, list) or not lines:
        return None, "missing_items"
    items = []
    discounts = []
    for index, line in enumerate(lines, 1):
        try:
            if not isinstance(line, Mapping):
                raise ValueError()
            amount = Decimal(str(line.get("amount")))
            if not amount.is_finite():
                raise ValueError()
            if amount < 0:
                label = str(line.get("itemDescription01") or "").strip()
                ref = re.fullmatch(r"/\s*([0-9]{1,32})", label)
                mapped = TEXT_DISCOUNTS.get((str(line.get("itemNumber") or ""), label))
                pid, expected_name = (ref.group(1), None) if ref else (mapped or (None, None))
                discount_qty = -Decimal(str(line.get("unit")))
                if not pid or not discount_qty.is_finite() or discount_qty <= 0 or discount_qty != discount_qty.to_integral_value():
                    return None, "financial_adjustment"
                discounts.append((pid, Decimal(money(-amount)), discount_qty, expected_name))
                continue
            amount = money(line.get("amount"))
            qty = Decimal(str(line.get("unit")))
            pid = line.get("itemNumber")
            name = line.get("itemDescription01")
            if not qty.is_finite() or qty <= 0 or not isinstance(pid, str) or not re.fullmatch(r"[0-9]{1,32}", pid) or not isinstance(name, str) or not name.strip():
                raise ValueError()
        except (TypeError, ValueError, InvalidOperation):
            return None, "invalid_line"
        items.append({"line_id":str(index),"product":name.strip(),"quantity":format(qty.normalize(),"f"),"amount":amount,"product_id":pid,"unit_price":None})
    discounted_quantities = {}
    for pid, discount, discount_qty, expected_name in discounts:
        candidates = [item for item in items if item["product_id"] == pid and Decimal(item["amount"]) > 0]
        if len(candidates) != 1:
            return None, "unmatched_or_ambiguous_discount"
        item = candidates[0]
        if expected_name is not None and item["product"] != expected_name:
            return None, "financial_adjustment"
        discounted_quantities[pid] = discounted_quantities.get(pid, Decimal(0)) + discount_qty
        if discounted_quantities[pid] > Decimal(item["quantity"]):
            return None, "financial_adjustment"
        net = Decimal(item["amount"]) - discount
        if net < 0:
            return None, "financial_adjustment"
        item["amount"] = format(net, ".2f")
    if not items or sum(Decimal(i["amount"]) for i in items) != subtotal or subtotal + tax != Decimal(total):
        return None, "unreconciled_total"
    for item in items:
        item["unit_price"] = format((Decimal(item["amount"])/Decimal(item["quantity"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), ".2f")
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

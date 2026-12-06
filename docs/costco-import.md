# Costco warehouse receipt preview

This experimental adapter reads a local JSON array exported from an authorized Costco account. It does not log in, access the network or import purchases.

From the repository root, with Python 3.12 installed:

```powershell
py -3.12 -m connector_lab.costco_preview "$HOME\Downloads\costco-export.json"
```

Replace the example filename with the actual downloaded file. Do not commit the export or upload it to GitHub. It can contain membership and payment information. Only aggregate preview counts should be shared.

The schema reference is [Costco Receipt Downloader](https://github.com/harrykhh/Costco-Receipt-Downloader/tree/de1c6261eb46f2e3a4415051f6e487d7f6f6cc44). Its extension is unofficial and has not been installed or approved by this project. Use only receipt exports obtained through authorized account access.

Exit codes: 0 = eligible records and no exclusions; 1 = exclusions or no eligible receipts; 2 = invalid, duplicate or unreadable input.

Eligibility requires an explicit positive sale, string transaction barcode, US-format date, positive quantities, string numeric product IDs and fully reconciled subtotal, taxes and total. Negative lines are eligible only when quantity is -1 and a slash-prefixed numeric reference identifies exactly one positive product line within the same receipt. Repeated discounts are applied separately. Unknown, ambiguous, excessive and nonnumeric adjustments are excluded. Normalized item amounts are net of matched discounts; unit prices are rounded to cents. Original amounts and separate savings are not yet stored. Household remains unknown. Payment data is not copied into normalized records. Online orders and return reconciliation are unsupported. Real export compatibility must be established before any production import.

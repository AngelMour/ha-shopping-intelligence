# Walmart Invoice Exporter workbook support

Verified workbook schema:
- Orders: Order Number, Order Date, Order Status, Order Total, Ship To, Refund, Fulfillment.
- Items: Order Number, Product Name, Qty, Price, Price Each, Status, Note, Walmart Item ID, Category.
- Not Fulfilled: Order Number, Product Name, Qty, Reason, Price (Not Charged).

Import design:
- Join on exact order number, preserving it as a string.
- Eligible order statuses: Delivered, In store, Picked up, Partly canceled.
- Exclude Canceled and Ready for pickup from completed history.
- Exclude unfulfilled sheet rows from purchased items. Do not blindly match their product names against fulfilled lines; substitutions can coexist.
- Exclude refunded and returned item rows from replenishment predictions. Preserve source order totals separately; do not infer net spending from item sums.
- Retain repeated item lines until their provenance can be validated.
- Use Walmart Item ID as retailer-specific identity, never as a universal UPC.
- Parse dates and decimal amounts explicitly; fail closed on invalid values.
- Keep full shipping addresses, payment details and actual receipts out of GitHub. Derive local household labels from user-configured mappings; unmatched locations remain unknown.
- Preview import counts and skipped records before writing; upsert by retailer and order ID.
- Initial implementation must be tested against synthetic fixtures and local export before deployment.

No account credentials or actual customer records are included in this document.

## Set up the collector on Windows

From a signed-in Windows desktop, open PowerShell in a trusted local copy of
this repository. Keep the files in `bridge/` together. Check dependencies first.

```powershell
.\bridge\setup-walmart-collector.ps1
```

To copy the bundled collector into your Windows home folder, explicitly run:

```powershell
.\bridge\setup-walmart-collector.ps1 -Install
```

The setup checks for Node.js 22 or newer, Chrome, the separately installed
Walmart exporter, the collector script and an interactive session. It prints
the remaining steps and returns exit code 1 when a dependency is still missing.
The bundled script can be installed even if another dependency is missing.
Re-running setup with an identical collector is safe. If an existing file
differs, setup stops and preserves it so you can review and back it up.

Install the reviewed exporter separately. Sign in on Walmart's website
and complete pairing separately. This setup copies only the first-party
collector script and does not download software, read credentials, select
history, enable scheduled collection or import receipts.

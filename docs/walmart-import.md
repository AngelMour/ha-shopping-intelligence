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

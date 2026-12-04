# Shopping Intelligence for Home Assistant

**0.1.0-alpha.1 — local-import foundation; not production ready.**

Independent integration for household purchase history from Walmart, Costco and Sam's Club. Not affiliated with these retailers. This alpha imports normalized itemized receipts locally and exposes aggregate sensors; it does not authenticate with retailers, retrieve orders automatically or change shopping lists.

## Installation (development only)
Copy `custom_components/shopping_intelligence` into a disposable Home Assistant test instance, restart, and add Shopping Intelligence from Settings > Devices & services. Use the `shopping_intelligence.import_receipt` action with the synthetic example in `examples/receipt.yaml`. Keep receipts and credentials out of GitHub.

## Roadmap
1. Test integration lifecycle and administrative receipt import in HA.
2. Validate authorized Walmart receipt retrieval, then Costco and Sam's Club.
3. Add product matching and replenishment suggestions with approval before list edits.
4. Add dashboard and optional Alexa synchronization.

Database: `shopping_intelligence/purchases.sqlite3` under the HA configuration directory, separate from Recorder. USD only. No live retailer access yet. Run `python -m unittest discover -s tests -v` for standalone database tests. License selection pending owner approval.

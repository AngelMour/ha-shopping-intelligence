# Shopping Intelligence for Home Assistant

**0.1.0-alpha.2 — local-import foundation; not production ready.**

This independent project aims to use household purchase history from Walmart, Costco and Sam's Club to provide replenishment suggestions. It is not affiliated with these retailers. This alpha does not log in to retailer accounts or automatically retrieve orders. It imports normalized itemized receipts via an administrative action and exposes aggregate sensors. No shopping list changes are performed.

## Developer installation

Use a disposable Home Assistant test instance first. Copy `custom_components/shopping_intelligence` to the instance's `custom_components/` directory, restart the test instance, then add Shopping Intelligence in Settings > Devices & services. This code has not been validated against a running Home Assistant instance. Review the integration before installing on production. Use the `shopping_intelligence.import_receipt` action with the synthetic example in `examples/receipt.yaml`. Importing the same retailer and receipt ID replaces that receipt and its lines. Refresh the local summary using the provided button. No network connection is required by this alpha.

Database: `shopping_intelligence/purchases.sqlite3` within the HA config directory. Removing the integration does not delete the database. Back it up separately if needed. Keep purchase information private; never commit real receipts, browser sessions or credentials. USD only; receipt totals include any taxes/discounts recorded in the supplied total. Returns, cross-store product matching, authentication, and receipt-specific validation are future work. Product counts currently use normalized exact names, not UPC matching. Empty totals mean no imported records, not verified zero retailer spending.

## Roadmap

1. Test setup, unload, service permissions and sensors on a development HA instance.
2. Verify Walmart receipt access using user-authorized supported methods; add a tested connector or manual import adapter. Do not bypass CAPTCHA or retailer access controls.
3. Repeat for Costco and Sam's Club. Keep authentication optional and separate from the database.
4. Validate product identity, unit quantities, returns and duplicate transactions.
5. Generate conservative replenishment suggestions with approval before shopping list changes.
6. Add dashboard summaries and optional Alexa synchronization; never place orders.

## Tests

Run `python -m unittest discover -s tests -v` from the repository root. These are standalone database tests only; HA integration tests remain outstanding.

## Publishing

This repository is public, but the integration is an experimental alpha. Do not publish as a stable or Marketplace-ready integration until testing and repository metadata are complete. License selection is proposed, pending owner approval.

## Receipt cleanup

The administrator-only `shopping_intelligence.delete_receipt` action removes one exact retailer/receipt ID pair and requires `confirm: true`. This is irreversible without a copy of the receipt. No bulk deletion is provided.

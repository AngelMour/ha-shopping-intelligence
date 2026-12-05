# Shopping Intelligence Companion for Home Assistant

![Shopping Intelligence Companion](shopping_intelligence_companion/logo.png)

**0.2.0-alpha.6 — experimental local purchase intelligence; not production ready.**

This independent project aims to use household purchase history from Walmart, Costco and Sam's Club to provide replenishment suggestions. It is not affiliated with these retailers. The core integration does not itself log in to retailer accounts. An experimental separate Windows bridge supports user-authorized Walmart invoice collection and scheduled receipt imports. The integration imports normalized itemized receipts via an administrative action, exposes aggregate sensors, and provides household-specific purchase-cycle recommendations and persistent dismissals. Imports and recommendations do not automatically modify shopping lists.

## Developer installation

Use a disposable Home Assistant test instance first. Copy `custom_components/shopping_intelligence` to the instance's `custom_components/` directory, restart the test instance, then add Shopping Intelligence in Settings > Devices & services. The Walmart bridge and core integration have been exercised on a running Home Assistant instance, but broader clean-install and automated integration testing remain outstanding. Review the integration before installing on production. Use the `shopping_intelligence.import_receipt` action with the synthetic example in `examples/receipt.yaml`. Importing the same retailer and receipt ID replaces that receipt and its lines. Refresh the local summary using the provided button. No network connection is required by this alpha.

Database: `shopping_intelligence/purchases.sqlite3` within the HA config directory. Removing the integration does not delete the database. Back it up separately if needed. Keep purchase information private; never commit real receipts, browser sessions or credentials. USD only; receipt totals include any taxes/discounts recorded in the supplied total. Returns, cross-store product matching, authentication, and receipt-specific validation are future work. Product counts currently use normalized exact names, not UPC matching. Empty totals mean no imported records, not verified zero retailer spending.

## Roadmap

The approved next direction is a [local-first retailer account connector architecture](docs/retailer-connectors.md). Preserve the existing Walmart Windows bridge as a migration fallback. Consumer sign-in and retailer collection capabilities must be verified separately for each retailer.

1. Define an independent adapter contract, synthetic test fixtures and a test-only job runner.
2. Wrap the existing Walmart bridge and verify receipt and synchronization parity.
3. Evaluate a local companion app and user-controlled authentication, including MFA, session expiry and reconnect.
4. Add guided account configuration, household assignment and retention controls.
5. Independently evaluate Costco and Sam's Club before implementing supported collection paths.
6. Validate deduplication, refunds, recovery, privacy, security and clean-install behavior before public release.

## Tests

Run `python -m unittest discover -s tests -v` from the repository root. These are standalone database tests only; HA integration tests remain outstanding.

## Publishing

This repository is public, but the integration is an experimental alpha. Do not publish as a stable or Marketplace-ready integration until testing and repository metadata are complete. License selection is proposed, pending owner approval.

## Receipt cleanup

The administrator-only `shopping_intelligence.delete_receipt` action removes one exact retailer/receipt ID pair and requires `confirm: true`. This is irreversible without a copy of the receipt. No bulk deletion is provided.

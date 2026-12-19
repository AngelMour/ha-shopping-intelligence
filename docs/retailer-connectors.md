# Local-first retailer account connectors — v0.3 design

Status: approved development direction, not implemented. Preserve the working v0.2 Walmart Windows bridge as fallback until parity is verified.

## User experience
Install integration and optional companion app; choose retailer and account label; assign household; initiate retailer sign-in in a user-controlled browser; complete MFA or CAPTCHA manually; preview import scope and explicitly enable scheduled sync. Show last attempt, last success, imported counts, reconnect-required and disconnect controls. Multiple accounts per retailer supported by design. No automatic purchases.

## Architecture
- HA integration owns normalized receipts, household separation, recommendations and dashboards.
- Companion app owns retailer adapters, session storage, collection jobs and retry scheduling. Develop independently of production. Evaluate HA OS app packaging and browser compatibility before claiming Windows-free operation.
- Prefer documented consumer authorization and receipt APIs where available. Otherwise evaluate user-authorized browser collection subject to retailer terms and access controls. Do not invent OAuth endpoints, bypass CAPTCHA, evade bot controls or collect passwords through HA forms.
- Existing Walmart exporter is the first transitional adapter; investigate its licensing and integration interface before redistributing or bundling anything.
- Costco and Sam's Club each require separate feasibility and terms review. Manual receipt import remains supported.

## Adapter contract
Each adapter exposes capabilities, connection status, interactive authorization initiation, incremental discovery, receipt retrieval, normalization and disconnect. Use explicit outcomes: connected, reconnect_required, unsupported, transient_error, complete, partial. A partial collection cannot report full success. Persist checkpoints after confirmed receipt acceptance only. Use retailer/account scope for checkpoints and validate receipt identity across accounts to avoid duplicate imports. Preserve household evidence, exclusions and source provenance. Never infer household from retailer alone.

## Security and privacy
Store sessions locally with restrictive permissions, never in source control, logs, dashboards or generic receipt attributes. Use least privilege and an authenticated local app-to-integration channel; existing administrative import action is transitional, not a public endpoint. Evaluate backup treatment of secrets and browser state. No cloud relay by default. Disconnect stops collection and removes locally held session material; explain separately how retailer-side revocation and deletion of imported records work. Provide explicit retention and deletion controls before public release.

## Delivery milestones
1. Define adapter contract and synthetic fixtures; build test-only adapter and job runner.
2. Wrap the existing Walmart collection workflow behind the contract and compare receipt counts, duplicates, status and restart behavior.
3. Prototype user-controlled retailer sign-in and local session renewal. Verify feasibility of HA OS companion app; retain desktop fallback if required.
4. Add guided HA configuration and reauthentication flow, account/household mapping, scope selection and health monitoring.
5. Independently assess and implement Costco and Sam's Club, then additional stores.
6. Test clean install, upgrade, disconnect, multi-account deduplication, refund handling, recovery, security and documentation; select license with owner approval before public distribution.

## Acceptance gates
No production switch until a preview/test installation demonstrates equivalent or better receipt accuracy and repeated successful scheduled runs. No mandatory commercial service. Existing purchase data, dismissals and dashboard behavior must remain intact. Authentication capability is retailer-dependent and not promised. Public release requires explicit review of retailer terms, dependencies and licensing.

## Windows historical import from existing exporter data

After signing in through the retailer and authorizing the existing Windows exporter,
preview an inclusive purchase-date window using the local bridge:

```powershell
node bridge/walmart-collect-sync.mjs --history=2025-01-01..2025-03-31
```

The preview reports aggregate counts only. The date window is not household or
account scope. Keep shared exports in preview. For a verified single-account,
single-household export, review the preview and explicitly name the household:

```powershell
node bridge/walmart-collect-sync.mjs --history=2025-01-01..2025-03-31 --changed --single-household=tulsa
```

A historical write requires a household declaration and refuses the entire
transfer before any checkpoint or receipt write if an eligible receipt in the
window has a different or unknown household. Address labels cannot establish
account ownership. The bridge skips unchanged receipts and records a checkpoint
after each successful transfer. Use the same window and household to retry after
correcting an interruption.

The command reads existing exporter records using the existing bounded scan.
Only eligible receipts with valid purchase dates inside the window can be
transferred. Historical scope cannot be combined with collection. The installed
script is self-contained and the existing scheduled invocation is unchanged.

## Windows exporter reconnect readiness

Walmart documents consumer purchase history through the customer's signed-in
account. Marketplace order APIs serve sellers and do not establish a consumer
receipt API or OAuth flow. The existing Windows path uses the separately
installed third-party exporter, its Chrome extension, and its local helper.
Its installation and use are subject to the upstream terms and license.
This project does not distribute the exporter or handle Walmart credentials.

- [Walmart consumer purchase-history help](https://www.walmart.com/help/article/view-purchase-history/f56a1afbf3b5428bb69f0124daa49108)
- [Walmart Marketplace seller orders API](https://developer.walmart.com/us-marketplace/docs/get-all-orders)

Run `node bridge/walmart-collect-sync.mjs --check-receipt-access` on the existing
Windows setup. The check requests extension status once, followed by at most
one already-exported order. It starts no collection and writes no receipts or
checkpoints. A successful result confirms only that a local invoice with line
items is readable. Companion pairing verifies the collector separately.
Neither check can establish a current Walmart sign-in from cached data.

If the local helper is disconnected, check the Chrome extension first. If the
exporter explicitly reports expired sign-in or a challenge, open Walmart
directly and handle retailer sign-in, MFA or consent yourself. Retry explicitly
after resolving the prompt. An unsupported response or transient failure does
not establish retailer authorization. The existing Windows scheduled command
is preserved and stops when the exporter explicitly reports an authorization
or consent refusal. Exporter versions that expose only extension connectivity
leave the live retailer authorization state unknown.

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

### Response and recovery contract

The [MCP relay implementation](https://github.com/hppanpaliya/walmart-invoice-mcp/blob/a2bb8d5aee8ea31899c8e4da243603f9745231f9/src/server.js)
returns JSON text on success and can return plain diagnostic text with
`isError: true`. Its [MIT license](https://github.com/hppanpaliya/walmart-invoice-mcp/blob/a2bb8d5aee8ea31899c8e4da243603f9745231f9/LICENSE)
covers the relay. It grants no access to retailer accounts or permission to
redistribute the separate extension. The [extension bridge](https://github.com/hppanpaliya/Walmart-Invoice-Exporter/blob/6649be52600f891dedabffcf0a1b820db4c70137/public/mcp-bridge.js)
separately gates collection on local action permission. These are source
references, not confirmation of the user's installed versions.

The collector accepts JSON in MCP text blocks and compatible
[`structuredContent`](https://modelcontextprotocol.io/specification/2025-11-25/server/tools).
If both are present they must agree. A JSON-RPC error, MCP tool error,
malformed reply, failed outcome or explicit refusal stops the operation.
For example, `error.message`, `message`, `reason`, `code`, or `outcome` may
carry an authorization or consent refusal alongside a successful-looking
flag. Recognized prompts such as "Sign in to continue" stop the run even
without an error code. Free-form wording may vary across exporter versions.
Negative signals are defensive checks, never proof of authentication.

| Tool | What the collector checks |
| --- | --- |
| `get_status` | Boolean `connected` describes extension connectivity. Check for an error in the Walmart provider result too. |
| `get_collection_progress` and `get_invoice_job` | Boolean `isCollecting` and `running` must both be false before discovery. An error or interrupted run takes precedence over idle flags. |
| `start_collection` and `collect_invoices` | Require a positive `started`, `success` or `ok` acknowledgment. Existing progress checks still govern completion. |
| `export_orders` | A page with an `orders` array or the legacy bare array. A nonempty invoice with a named line can verify local readability. Empty exports cannot verify access. |

The one-shot check emits one `SI_RECEIPT_ACCESS` JSON result. Only
`receipt_access=verified_local_export` exits successfully. Missing helper
pairing or a disconnected extension gives `reconnect_required` with
`retailer_authorization=unknown`. Restore local pairing separately. A missing
tool gives `unsupported`. Startup, transport, malformed or unclassified
failures give `transient_error`. No readable cached lines gives `unknown`.

An explicit retailer challenge gives `reconnect_required` for both values.
Resolve the prompt yourself, then run the check again. The failed invocation
does not resume or replay a collection. A new invocation evaluates fresh
responses. The unchanged Windows schedule still runs `--collect --changed`
and retains the bounded wait for extension startup. When the exporter has
no live session signal the collector cannot detect silent retailer expiry in
advance. Even a successful local check leaves retailer authorization unknown.

### When a previous job still blocks collection

The [exporter progress tools](https://github.com/hppanpaliya/Walmart-Invoice-Exporter/blob/6649be52600f891dedabffcf0a1b820db4c70137/public/mcp-bridge.js#L270-L298)
can return idle flags alongside the previous job's result. Restarting the
collector, signing in or reading cached receipts does not clear that result.

- For a [stopped crawl](https://github.com/hppanpaliya/Walmart-Invoice-Exporter/blob/6649be52600f891dedabffcf0a1b820db4c70137/public/background-main.js#L471-L480),
  `challenge` requires you to handle the retailer prompt in Chrome.
  `incomplete` indicates an unfinished crawl without evidence of a sign-in
  problem. Inspect the cause, then complete a manual collection in the
  exporter and confirm it finished without interruption.
- For failed invoices, inspect the previous job, resolve any reported prompt
  and complete a manual invoice job through a supported exporter control.
  The [bridge initializes its own job state](https://github.com/hppanpaliya/Walmart-Invoice-Exporter/blob/6649be52600f891dedabffcf0a1b820db4c70137/public/mcp-bridge.js#L380-L394).
  A panel download may leave that state unchanged. If your version cannot
  produce a clean job result, leave collection stopped. Do not clear browser
  storage or change access settings to bypass this check.

Before starting discovery each invocation checks for idle tools, no current
refusal, no retained interruption or invoice failures, and matching total,
processed and saved counts when counters are supplied. It cannot attest to
a manual action or a live session. The collector never starts a job to clear
an old failure. A fresh run is subject to the same checks.

Run `node --test bridge/test-walmart-history-scope.mjs` for the synthetic
installed-script tests. They replace both the helper and transfer destination.

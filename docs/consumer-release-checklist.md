# Walmart consumer release checklist

Goal: a new Home Assistant user can install Shopping Companion, connect Walmart through retailer-controlled sign-in, select history, enable synchronization and verify import without command-line setup.

## Acceptance gates

- [ ] Clean HA OS install on supported architecture, without existing developer configuration.
- [ ] Guided collector installation and scoped pairing without manually copying tokens.
- [ ] Retailer-controlled login; MFA and CAPTCHA remain user-controlled.
- [ ] Explicit history range and scheduling opt-in; no collection on label creation alone.
- [ ] Historical import reconciles itemized totals, deduplicates across repeated runs and preserves existing records.
- [ ] Scheduled incremental synchronization survives restart; expired login shows reconnect required, not success.
- [ ] Disconnect stops collection and removes locally held connection material; retained receipt policy is explicit.
- [ ] Account isolation and household selection work without hardcoded personal locations.
- [ ] Supported dependencies, retailer terms, privacy and redistribution licensing reviewed.
- [ ] Independent fresh-user test without developer assistance; owner approval before release or production deployment.

## Current evidence

Existing Windows bridge works on the owner's installation but is not a consumer-ready installer. The companion onboarding checklist is a preview, not retailer authorization. Keep the existing bridge as fallback. Costco and Sam's Club expansion paused.

## Development queue

1. Review existing Walmart bridge dependency and supported authorization feasibility; document installer options and limitations.
2. Implement guided collector setup in isolated development, with synthetic fixtures and failure cases.
3. Add verified connection, history scope and scheduler state only when backed by real capabilities.
4. Test clean install and reconnect, then request necessary live user validation once other gates are ready.

Routine development, tests, documentation and low-risk reviewed merges may proceed autonomously. Production changes, major architecture decisions, paid services and public releases require owner approval. No private receipts or credentials in repository or CI.

## Progress — 2026-12-06

- PR #20 remains open; previous onboarding code head cce0778 passed Companion preview tests. Exact newer head checks not observed; no merge.
- Clarified that the setup preview does not install or pair the desktop collector. The current Windows installer requires Node, Chrome, an interactive Windows session, a separate exporter pairing token and an HA access token. The next implementation must reduce manual configuration without exposing credentials or bundling an unreviewed dependency.

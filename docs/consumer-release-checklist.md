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

## Progress — 2026-12-24

Issue #32 starts from main `6608b652ed162cb6b26869b3999bb1d272971136` after
the synthetic retailer reconnect checkpoint. Collector readiness and cached
receipt access provide no live sign-in evidence.

- The scheduled launcher validates process exit and receipt counts before
  sending its persistent sync heartbeat. Signed report delivery and Companion
  acknowledgment are logged separately. A failed acknowledgment can fail the
  task without erasing a valid local collection result.
- After a disconnect, check the exporter and configured broker separately.
  Have the owner complete any retailer sign-in or consent in Chrome. Confirm
  the exporter reports a clean idle result before another collection. A
  request to start a broker gives no availability evidence. Only an authorized
  operator can restore it. Check the next scheduled heartbeat and Companion
  acknowledgment separately after that recovery.
- The synthetic launcher and collector checks exercise telemetry, reconnect,
  acknowledgment, interruption and checkpoint restart. Signed scheduled
  checkpoints are scoped by destination and configured pairing account.
  Initial use of that scope may replay receipts from the older cache. The
  receiver upserts by retailer and receipt ID, so replay can occur without
  duplicating stored receipt rows. This provides neither exactly-once delivery
  nor full retailer-account or household isolation.
- The next checkpoint is account isolation with clean-install evidence. Live
  retailer access, supervised reconnect verification and a production switch
  still require separate approval.

## Progress — 2026-12-25

Issue #32, draft #33, base `6608b652ed162cb6b26869b3999bb1d272971136`.
This synthetic follow-up addresses the interrupted launcher review on
`61b933da58a817e7180a5f3640543cfa282be403`.

- `bridge/test-signed-sync.ps1` exercises the orchestration in
  `bridge/schedule-walmart.ps1` with fake processes, listener, mutex and
  transport. A simulated timeout leaves a listener that blocks the next
  invocation. External cleanup permits a later heartbeat and signed
  acknowledgment. An unknown owner, failed port query, unconfirmed parent
  exit or retained listener cannot produce a successful sync. A logging
  failure during finalization still releases the mutex and clears the
  collector environment.
- The daily 7 PM task, 30-minute task limit, opt-in and manual Windows path
  remain in place. The launcher allows up to 28 minutes after readiness
  polling for collection, then reserves time for cleanup and reporting.
  It waits up to five seconds for the launched parent after termination
  and polls for listener shutdown for up to two seconds. A free port is
  evidence about the listener only. It cannot prove every descendant exited.
- If cleanup is uncertain, have an authorized operator check the collector,
  identify the owner of TCP port 8924 and close only a confirmed stale
  exporter relay. Leave unknown processes alone. Verify a clean idle exporter
  job before resuming. Keep collection stopped if clean recovery is unavailable.
  Check the next scheduled heartbeat and, when enabled, Companion acknowledgment
  separately. Retailer prompts still require manual resolution.
- Local Windows checks passed for signed reporting, all 64 readiness cases
  (`bridge/test-collector-preflight.ps1`), synthetic setup
  (`bridge/test-collector-setup.ps1`) and all 20 collector tests
  (`bridge/test-walmart-history-scope.mjs`). Both this branch and the base
  had six SQLite fixture cleanup errors in 76 repository tests and two
  POSIX file mode failures in 45 Companion tests on Windows.
- Next, obtain independent QA on the updated draft. Full account and
  household isolation, clean installation and separately approved live
  authorization and recovery checks remain open.

## Progress — 2026-12-27

### Scheduled collector cleanup hold

The launcher creates `collector-cleanup.hold` in
`%LOCALAPPDATA%\ShoppingIntelligence` before starting the collector and
clears it only after confirming collector exit and verifying that TCP 8924
is free within the shutdown window. Once armed, the hold survives a failed
launch, interruption, unconfirmed exit, retained listener or failed query.
Subsequent invocations check the file before probing the port or starting
the collector. A later vacant port or an acknowledged failure report cannot
clear it. The port check alone cannot prove that every descendant exited.

When the scheduled task is idle, have an authorized operator verify that the
previous collector and its helper or relay have stopped and that the exporter
has a clean idle job. Then remove only `collector-cleanup.hold`. Leave the file
in place when those checks are inconclusive. Check the result and, if enabled,
the Companion acknowledgment on the next scheduled invocation. The launcher
continues to check TCP 8924 independently of the hold.

For #32 / draft #33 on base `6608b652ed162cb6b26869b3999bb1d272971136`,
the new synthetic check reproduced premature removal on `18a1ada`.
`bridge/test-signed-sync.ps1` now checks that `bridge/schedule-walmart.ps1`
keeps the hold throughout relay shutdown. After a termination timeout,
retained listener or failed shutdown query, two attempts with a vacant port
each report failure with zero receipt counts and no collector or browser
launch. A separate invocation succeeds after simulated operator clearance.
Normal shutdown and a briefly draining relay clear the hold automatically.

Local Windows verification passed the launcher, 64 readiness cases, setup
and 20 Node tests. The branch and unchanged main both had six SQLite cleanup
errors in 76 repository tests and two file mode failures in 45 Companion tests.
Next is independent QA of the revised draft. Clean installation, full account
and household isolation and separately approved live recovery remain open.

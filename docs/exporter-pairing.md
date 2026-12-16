# Local exporter pairing — phase 1

The companion remains ingress-only. Do not open host ports, expose a public callback, or grant the exporter a Home Assistant administrator token for pairing.

## Transport boundary

First verify a local exporter through an authenticated, account-scoped challenge/response. The user explicitly selects the Walmart profile and transfers a short-lived challenge to the local client; the client returns a signed response via the authenticated companion UI. This is a transport-independent test, not a live connection, retailer authorization, or proof of a successful import. Pairing alone never enables collection.

For unattended operation, a separate least-privilege transport must be designed and verified. Prefer a companion-owned outbound request to an explicitly configured local endpoint with authenticated encryption, or a narrowly scoped HA integration channel. Do not reuse administrator credentials, browser session cookies, or ingress headers. Preserve the existing scheduled Windows task unchanged until parallel validation succeeds.

## Pair a Windows collector

1. In Home Assistant, open the Companion app and select **Enroll exporter** on the intended Walmart profile. Keep the secret private and complete the first proof within 15 minutes.
2. From the trusted local repository copy, run `./tools/exporter-pairing.ps1 -Action Enroll -AccountKey <account-key>` and paste the secret into the hidden prompt. Windows protects the local secret for the current user.
3. Select **Generate challenge** on the same profile. Run `./tools/exporter-pairing.ps1 -Action Prove -AccountKey <account-key> -Challenge <challenge>` and submit the output as the exporter proof within five minutes and before enrollment expires.
4. If the enrollment expires, start again and replace the local secret through the hidden prompt. Previously verified enrollments continue to work until revoked or rotated. To disconnect pairing, revoke it in Companion and use the utility's `Forget` action on Windows.

## Protocol requirements

- Each enrollment belongs to one HA user, retailer and account key; household is read from the existing profile, never assigned by an untrusted report.
- Use random high-entropy enrollment secrets, expiration, single-use challenges and constant-time proof checks.
- Persist enrollment and last verified contact separately from purchase checkpoints; revoke pairing independently of retailer authorization and receipt deletion.
- A challenge response proves possession of the enrollment secret only. UI must not label it retailer-connected or successful synchronization.
- A future authenticated exporter report must contain a unique job ID, timestamp, outcome and bounded counts. Distinguish exporter contact, receipt acceptance and retailer authorization; never advance last successful import on partial/error results.
- No receipt contents, passwords, browser cookies or tokens in GitHub or diagnostics. No automatic collection or sync-now until an actual authenticated transport and durable receipt acceptance are implemented.

## Gates

1. Test protocol proof, expiry, account scope, replay rejection and revocation with synthetic data.
2. Implement UI enrollment and local client with protected secret storage; test with a synthetic profile.
3. Choose and implement a least-privilege automated transport; verify against actual exporter output without changing production scheduling.
4. Verify receipt parity, household mapping, restart recovery, error handling and duplicate avoidance before enabling scheduling or migration.

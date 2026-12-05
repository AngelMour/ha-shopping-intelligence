# Household receipt review (preview)

Requires Shopping Intelligence 0.2.0-alpha.8 and Shopping Companion 0.3.0-alpha.11.

## Setup

1. Back up the Home Assistant purchase store and application configuration before upgrading.
2. Upgrade the integration and restart Home Assistant; upgrade Companion.
3. Use the administrator-only `shopping_intelligence.household_review` action to inspect aggregate counts and paginated receipt metadata. This action works independently of Companion configuration.
4. Verify a trusted HTTPS Home Assistant origin is reachable from the Companion container. Do not disable TLS verification or expose new ports solely for this feature.
5. In Home Assistant Developer Tools > Actions, call `shopping_intelligence.configure_household_review` with `enabled: true` and request its response. This rotates the dedicated capability token. Keep it private; do not paste it into chat, issue reports or screenshots.
6. In Companion configuration set `review_enabled: true`, `review_url` to that HTTPS origin (no path), `review_owner` to the SHA-256 hex digest of the intended ingress user's ID (the existing MQTT owner binding can be reused if it belongs to that user), and `review_token` to the dedicated token. Restart Companion.
7. Open Shopping Companion as that user, select Household review, and compare counts against the administrator action before changing any assignments.

## Use

Filter by Unassigned, Tulsa or Rexburg. Match the purchase date, amount and receipt identifier to trusted evidence before confirming a correction. Uncertain receipts should remain unassigned. Corrected receipts can be reviewed in their destination group or restored to the latest source classification. Corrections survive reimports and affect household recommendations, not receipt amounts or product lines. No bulk guessing or automatic reclassification is performed.

## Access and limitations

The feature is disabled by default. The capability authorizes only reading household review metadata and changing exact receipt household labels. It is not a general Home Assistant access token. Anyone possessing the capability token can exercise those two operations; keep it confidential. The selected Companion owner sees the whole local household review queue, not just one retailer account. Home Assistant stores only a digest; Companion retains the token in its application options. Treat app configuration and backups as sensitive. HTTPS certificate verification is mandatory. Live Home Assistant routing, ingress and TLS compatibility must be verified after upgrade; CI uses a simulated HA view adapter.

## Disable and recover

Call `shopping_intelligence.configure_household_review` with `enabled: false` to revoke the token. Disable review in Companion configuration, clear the token and restart the app. This does not delete existing corrections or receipts. To undo a specific correction, use Restore retailer classification in the UI or the admin action with household `restore_source`, the correct expected household, and explicit confirmation. A rollback to older integration code will ignore the new override table; preserve the database when rolling back. Restoring an earlier database backup may lose later purchases and corrections, so do not restore blindly.

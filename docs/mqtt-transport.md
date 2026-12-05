# MQTT transport safety gate

The shared Home Assistant Mosquitto broker must not be used for exporter credentials until per-user topic ACLs are proven to work. See https://github.com/home-assistant/app-mosquitto/issues/5 and https://github.com/home-assistant/addons/issues/4721.

Prefer an isolated standards-compliant MQTT broker for Shopping Intelligence if the shared broker cannot enforce the required permissions. Preserve the existing Home Assistant broker, clients and importer. No new externally accessible service should be enabled by default.

Transport requirements:
- TLS with server certificate verification for desktop connections.
- Separate publisher and subscriber identities; topic-scoped permissions, no anonymous access.
- Account-specific report topics, QoS 1, non-retained reports, bounded message size.
- Existing report HMAC, freshness and sequence checks remain mandatory; transport authentication does not replace report authentication.
- Verify denial of unauthorized publish and subscribe, cross-account delivery, invalid signatures, replay, restart recovery and reconnect before live rollout.
- No remote sync commands until command authentication, replay protection and explicit account enablement are tested.
- No administrator tokens, retailer credentials or raw receipt content in MQTT telemetry.
- A signed report is exporter-reported telemetry, not proof of receipt acceptance by Home Assistant.

Deployment remains disabled until the broker and client implementation pass isolated tests. No production broker configuration change is required for development.

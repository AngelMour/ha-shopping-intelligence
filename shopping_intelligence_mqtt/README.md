# Shopping Intelligence MQTT — development preview

Independent broker for aggregate signed reports only. This app does not modify or connect to the existing Home Assistant Mosquitto broker.

The host port mapping is disabled by default; automatic startup is disabled. The app refuses to start without a provisioned TLS certificate, key, password database and account-specific ACL. No default password is supplied. Do not use the CI fixture credentials or certificates.

Provisioning workflow, certificate trust distribution, production client authorization, network restrictions and clean-install tests are pending. Do not enable the host port or start the app in production until those steps pass. Raw receipts, retailer credentials and HA administrator tokens must never be sent through this broker.

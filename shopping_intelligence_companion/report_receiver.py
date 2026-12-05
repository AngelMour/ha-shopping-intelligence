"""Transport-neutral MQTT report receiver, disabled until explicitly wired.

Only the trusted local configuration supplies account-to-store mappings.
An MQTT message cannot select a file, HA user or retailer.
"""
import json
import re

TOPIC = re.compile(r"shopping-intelligence/v1/([0-9a-f]{32})/report")

class ReportReceiver:
    def __init__(self, bindings):
        self.bindings = {}
        for account, pairing in bindings:
            key = account.account_key
            if not re.fullmatch(r"[0-9a-f]{32}", key) or account.retailer != "walmart" or key in self.bindings:
                raise ValueError("Invalid or duplicate report binding")
            self.bindings[key] = (account, pairing)

    def receive(self, topic, raw, *, retained=False):
        if retained or not isinstance(topic, str) or not isinstance(raw, bytes) or len(raw) > 3072:
            return False
        match = TOPIC.fullmatch(topic)
        if not match or match[1] not in self.bindings:
            return False
        try:
            envelope = json.loads(raw.decode("utf-8"))
            if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
                return False
            if not isinstance(envelope["payload"], str) or not isinstance(envelope["signature"], str):
                return False
            account, pairing = self.bindings[match[1]]
            return pairing.accept_report(account, envelope["payload"], envelope["signature"])
        except (ValueError, TypeError, UnicodeError, RecursionError):
            return False

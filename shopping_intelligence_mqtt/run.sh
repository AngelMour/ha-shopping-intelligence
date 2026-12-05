#!/bin/sh
set -eu
mode=$(python3 -c 'import json,pathlib; p=pathlib.Path("/data/options.json"); print(json.loads(p.read_text()).get("mode","setup") if p.exists() else "setup")')
case "$mode" in
    setup) exec python3 /opt/si/provision-ui.py ;;
    broker) ;;
    *) echo "Invalid operating mode"; exit 1 ;;
esac
# Never generate credentials or a certificate on startup; provisioning is separate.
for file in passwords acl server.crt server.key; do
    if [ ! -s "/data/provisioned/broker/$file" ]; then
        echo "Broker not provisioned: required TLS or ACL material is absent."
        exit 1
    fi
done
# Migrate only the exact legacy single-account ACL; refuse unfamiliar policy.
# Preserve all existing passwords, certificates and keys.
python3 - <<'PY'
from pathlib import Path
import re, os, tempfile
root = Path("/data/provisioned/broker")
acl = root / "acl"
old = acl.read_text()
match = re.fullmatch(r"user exporter_([0-9a-f]{32})\ntopic write shopping-intelligence/v1/\1/report\nuser companion\ntopic read shopping-intelligence/v1/\1/report\n", old)
if match:
    key = match[1]
    base = "shopping-intelligence/v1/" + key
    new = f"user exporter_{key}\ntopic write {base}/report\ntopic read {base}/ack\nuser companion\ntopic read {base}/report\ntopic write {base}/ack\n"
    fd, name = tempfile.mkstemp(prefix=".acl-", dir=root)
    try:
        with os.fdopen(fd, "w") as out:
            out.write(new)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, acl)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    print("Migrated legacy report ACL to account-scoped acknowledgments.")
else:
    # Existing modern ACL must have the same exact, least-privilege shape.
    if not re.fullmatch(r"user exporter_([0-9a-f]{32})\ntopic write shopping-intelligence/v1/\1/report\ntopic read shopping-intelligence/v1/\1/ack\nuser companion\ntopic read shopping-intelligence/v1/\1/report\ntopic write shopping-intelligence/v1/\1/ack\n", old):
        raise SystemExit("Unrecognized broker ACL; refusing automatic startup.")
PY
# Allow traversal to broker material without granting access to private CA or client passwords.
chown root:mosquitto /data/provisioned
chmod 750 /data/provisioned
# Only the dedicated broker user needs access to these files.
chown root:mosquitto /data/provisioned/broker
chmod 750 /data/provisioned/broker
for file in passwords acl server.crt server.key; do
    case "$file" in
        passwords|acl) chown mosquitto:mosquitto "/data/provisioned/broker/$file" ;;
        *) chown root:mosquitto "/data/provisioned/broker/$file" ;;
    esac
    chmod 640 "/data/provisioned/broker/$file"
done
exec mosquitto -c /etc/mosquitto/si.conf

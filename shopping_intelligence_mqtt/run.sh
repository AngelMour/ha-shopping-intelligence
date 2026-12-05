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
# Allow traversal to broker material without granting access to private CA or client passwords.
chown root:mosquitto /data/provisioned
chmod 750 /data/provisioned
# Only the dedicated broker user needs access to these files.
chown root:mosquitto /data/provisioned/broker
chmod 750 /data/provisioned/broker
for file in passwords acl server.crt server.key; do
    chown root:mosquitto "/data/provisioned/broker/$file"
    chmod 640 "/data/provisioned/broker/$file"
done
exec mosquitto -c /etc/mosquitto/si.conf

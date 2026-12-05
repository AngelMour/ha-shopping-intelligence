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
    if [ ! -s "/data/mqtt/$file" ]; then
        echo "Broker not provisioned: required TLS or ACL material is absent."
        exit 1
    fi
done
# Only the dedicated broker user needs access to these files.
chown root:mosquitto /data/mqtt
chmod 750 /data/mqtt
for file in passwords acl server.crt server.key; do
    chown root:mosquitto "/data/mqtt/$file"
    chmod 640 "/data/mqtt/$file"
done
exec mosquitto -c /etc/mosquitto/si.conf

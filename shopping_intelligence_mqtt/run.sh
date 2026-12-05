#!/bin/sh
set -eu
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

#!/usr/bin/env bash
set -euo pipefail
# Disposable CI credentials only. Never use on a live broker.
dir=$(mktemp -d)
name="si-mqtt-test-$$"
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; rm -rf "$dir"; }
trap cleanup EXIT
cp mqtt_lab/{mosquitto.conf,acl} "$dir/"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=SI-test-CA -keyout "$dir/ca.key" -out "$dir/ca.crt"
openssl req -newkey rsa:2048 -nodes -subj /CN=localhost -keyout "$dir/server.key" -out "$dir/server.csr"
printf 'subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\n' > "$dir/extensions"
openssl x509 -req -days 1 -in "$dir/server.csr" -CA "$dir/ca.crt" -CAkey "$dir/ca.key" -CAcreateserial -extfile "$dir/extensions" -out "$dir/server.crt"
mosquitto_passwd -b -c "$dir/passwords" exporter_a fixture-a-only
mosquitto_passwd -b "$dir/passwords" exporter_b fixture-b-only
mosquitto_passwd -b "$dir/passwords" companion fixture-companion-only
chmod 644 "$dir"/{passwords,server.key,server.crt,acl,mosquitto.conf,ca.crt}
chmod 755 "$dir"
port=$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
docker run -d --name "$name" -p "127.0.0.1:$port:8883" -v "$dir:/lab:ro" eclipse-mosquitto:2 mosquitto -c /lab/mosquitto.conf
test "$(docker port "$name" 8883/tcp | head -1)" = "127.0.0.1:$port"
python mqtt_lab/test_permissions.py "$port" "$dir/ca.crt"

python mqtt_lab/test_end_to_end.py "$port" "$dir/ca.crt" "$name" || { docker logs "$name"; exit 1; }

FROM alpine:3.22
RUN apk add --no-cache mosquitto mosquitto-clients python3 openssl
COPY mosquitto.conf /etc/mosquitto/si.conf
COPY provision-ui.py provision_mqtt.py /opt/si/
COPY run.sh /usr/local/bin/si-run
RUN chmod 755 /usr/local/bin/si-run
EXPOSE 8883 8099
ENTRYPOINT ["/usr/local/bin/si-run"]

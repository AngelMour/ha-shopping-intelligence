FROM alpine:3.22
RUN apk add --no-cache mosquitto
COPY mosquitto.conf /etc/mosquitto/si.conf
COPY run.sh /usr/local/bin/si-run
RUN chmod 755 /usr/local/bin/si-run
EXPOSE 8883
ENTRYPOINT ["/usr/local/bin/si-run"]

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY connector_lab/ ./connector_lab/
RUN pip install --no-cache-dir paho-mqtt==2.1.0
COPY onboarding.py household_review.py server.py pairing.py report_receiver.py mqtt_subscriber.py transport_config.py icon.png ./
EXPOSE 8099
CMD ["python", "server.py"]

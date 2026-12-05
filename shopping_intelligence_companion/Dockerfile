FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY connector_lab/ ./connector_lab/
COPY server.py pairing.py icon.png ./
EXPOSE 8099
CMD ["python", "server.py"]

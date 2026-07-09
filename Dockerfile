FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY refurb_watcher.py bot.py .

ENV PYTHONUNBUFFERED=1 \
    CONFIG_FILE=/data/config.json \
    STATE_FILE=/data/seen_products.json

VOLUME /data
CMD ["python", "bot.py"]

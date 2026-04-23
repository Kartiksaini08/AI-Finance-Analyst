FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY scripts ./scripts
COPY static ./static
COPY templates ./templates
COPY app.py .
COPY gunicorn.conf.py .
COPY docker-entrypoint.sh .

RUN mkdir -p /app/instance
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 5000

CMD ["./docker-entrypoint.sh"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --create-home app && mkdir /data && chown app /data
USER app

# The SQLite file lives in /data so it can be mounted as a volume.
ENV CRYPTO_BANK_DATABASE=/data/database.db PORT=8000
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:' + __import__('os').environ.get('PORT', '8000') + '/healthz', timeout=3)" || exit 1

# Set CRYPTO_BANK_SECRET_KEY at runtime (see README). One worker: the login throttle is in-process
# and SQLite is a single-writer database.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 4 wsgi:app"]

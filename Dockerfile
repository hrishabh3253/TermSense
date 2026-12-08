# TermSense web server (accounts, Q&A, compare, dashboard). Used by Render; works on any Docker host.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TERMSENSE_HOST=0.0.0.0 \
    TERMSENSE_DATA=/app/data

WORKDIR /app
COPY requirements-server.txt .
RUN pip install -r requirements-server.txt

COPY termsense ./termsense
COPY samples ./samples

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 app && mkdir -p /app/data && chown app /app/data
USER app

EXPOSE 8765
# Render sets $PORT; config.py reads it.
CMD ["python", "-m", "termsense.server"]

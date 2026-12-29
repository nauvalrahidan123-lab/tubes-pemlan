FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

RUN useradd --create-home --shell /usr/sbin/nologin appuser

COPY backend /app/backend
COPY database /app/database

RUN mkdir -p /app/backend/uploads /app/logs && chown -R appuser:appuser /app/backend/uploads /app/logs

WORKDIR /app/backend
USER appuser

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-*} --timeout-keep-alive 65"]

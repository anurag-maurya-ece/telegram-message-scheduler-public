FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DB_PATH=/app/data/bot.sqlite3
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --uid 10001 --create-home botuser \
    && mkdir /app/data \
    && chown botuser /app/data

COPY bot ./bot
USER botuser
CMD ["python", "-m", "bot.main"]

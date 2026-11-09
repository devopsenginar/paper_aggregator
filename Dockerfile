FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install --no-cache-dir ".[production]"

EXPOSE 5000

CMD ["sh", "-c", "paper-aggregator init-db && exec gunicorn --bind 0.0.0.0:5000 'app:create_app()'"]

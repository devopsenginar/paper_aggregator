FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install --no-cache-dir "."

EXPOSE 5000

CMD ["uvicorn", "app.asgi:create_api", "--factory", "--host", "0.0.0.0", "--port", "5000", "--workers", "1", "--no-access-log"]

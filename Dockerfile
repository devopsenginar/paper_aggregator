FROM python:3.11-slim AS builder

WORKDIR /build
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip wheel --no-cache-dir --wheel-dir /wheels ".[production,distributed]"

FROM python:3.11-slim AS runtime-base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

ENV HOME=/app

WORKDIR /app
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels 'research-paper-aggregator[production,distributed]' \
    && rm -rf /wheels \
    && useradd --uid 10001 --create-home --home-dir /app paperapp
USER paperapp

EXPOSE 5000

CMD ["uvicorn", "app.asgi:create_api", "--factory", "--host", "0.0.0.0", "--port", "5000", "--workers", "1", "--no-access-log"]

FROM runtime-base AS test
USER root
RUN pip install --no-cache-dir 'pytest>=8,<9'
COPY tests /app/tests
COPY tools /app/tools
USER paperapp
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM runtime-base AS runtime

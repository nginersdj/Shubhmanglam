FROM python:3.13-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.7 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
COPY libs/shared ./libs/shared
COPY services/astrology-kundli ./services/astrology-kundli

RUN uv sync --frozen --package astrology-kundli --no-dev


FROM python:3.13-slim AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN useradd --create-home --shell /bin/sh appuser \
    && chown -R appuser:appuser /app

COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appuser /app/libs/shared /app/libs/shared
COPY --from=builder --chown=appuser:appuser /app/services/astrology-kundli /app/services/astrology-kundli

USER appuser

EXPOSE 8005

CMD ["sh", "-c", "cd /app/services/astrology-kundli && alembic upgrade head && exec uvicorn --factory astrology_kundli.main:create_app --host 0.0.0.0 --port 8005"]

FROM python:3.13-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.7 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY libs/shared ./libs/shared
COPY services/llm ./services/llm

RUN uv sync --frozen --package llm-service --no-dev


FROM python:3.13-slim AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN useradd --create-home --shell /bin/sh appuser \
    && chown -R appuser:appuser /app

COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appuser /app/libs/shared /app/libs/shared
COPY --from=builder --chown=appuser:appuser /app/services/llm /app/services/llm

USER appuser

EXPOSE 8003

CMD ["sh", "-c", "cd /app/services/llm && alembic upgrade head && exec uvicorn --factory llm_service.main:app --host 0.0.0.0 --port 8003"]

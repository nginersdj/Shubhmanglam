FROM python:3.13-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.7 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY libs/shared ./libs/shared
COPY services/orders-payments ./services/orders-payments

RUN uv sync --frozen --package orders-payments --no-dev


FROM python:3.13-slim AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN useradd --create-home --shell /bin/sh appuser \
    && chown -R appuser:appuser /app

COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appuser /app/libs/shared /app/libs/shared
COPY --from=builder --chown=appuser:appuser /app/services/orders-payments /app/services/orders-payments

USER appuser

EXPOSE 8006

CMD ["sh", "-c", "cd /app/services/orders-payments && alembic upgrade head && exec uvicorn --factory orders_payments.main:create_app --host 0.0.0.0 --port 8006"]

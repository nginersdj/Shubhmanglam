FROM python:3.13-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.7 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY libs/shared ./libs/shared
COPY services/media-storage ./services/media-storage

RUN uv sync --frozen --package media-storage --no-dev


FROM python:3.13-slim AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN useradd --create-home --shell /bin/sh appuser \
    && mkdir -p /data/media \
    && chown -R appuser:appuser /data/media /app

COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appuser /app/libs/shared /app/libs/shared
COPY --from=builder --chown=appuser:appuser /app/services/media-storage /app/services/media-storage

USER appuser

EXPOSE 8007

CMD ["sh", "-c", "cd /app/services/media-storage && alembic upgrade head && exec uvicorn --factory media_storage.main:create_app --host 0.0.0.0 --port 8007"]

.PHONY: up down lint test migrate

up:
	docker compose up -d

down:
	docker compose down

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy .
	@if [ -f .importlinter ] || uv run python -c "import tomllib, pathlib, sys; d = tomllib.loads(pathlib.Path('pyproject.toml').read_text()); sys.exit(0 if d.get('tool', {}).get('importlinter', {}).get('contracts') else 1)"; then \
		uv run lint-imports; \
	else \
		echo "lint-imports: skipped (no import-linter contracts configured yet)"; \
	fi

test:
	uv run pytest

migrate:
	@set -e; for svc in services/*; do \
		if [ -f "$$svc/alembic.ini" ]; then \
			echo "Running migrations for $$svc"; \
			uv run --directory "$$svc" alembic upgrade head; \
		fi; \
	done

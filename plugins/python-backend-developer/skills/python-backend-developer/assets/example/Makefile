# Every target goes through `uv run`, so it uses the project's .venv and the locked versions -
# never whatever python or pip happens to be on PATH.
.PHONY: install check lint format typecheck test test-unit run serve migrate hooks image

# src/ is the import root: `config`, `controller`, `error`, `model`, `repository` and `service`
# are top-level packages, and nothing is installed into the venv.
export PYTHONPATH := src

install:            ## create .venv and install exactly what uv.lock says
	uv sync --locked

check: lint typecheck test   ## the gate: run before reporting any change finished

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

typecheck:
	uv run mypy

test:               ## unit + integration (needs Docker), coverage, contract export
	uv run pytest
	uv run python -m scripts.coverage_gate

test-unit:          ## no Docker, no network, about a second
	uv run pytest -m "not integration" --no-cov

run:                ## the service on :8000, its Postgres and gateway stub in containers
	uv run python -m scripts.dev

serve:              ## the production process, configured from the environment
	uv run python src/main.py

migrate:            ## apply migrations to $DATABASE_URL
	uv run alembic upgrade head

hooks:              ## lint, typecheck and unit tests on every commit
	git config core.hooksPath githooks

IMAGE ?= invoices:local
image:              ## the production image (UV_IMAGE=astral/uv:0.13 where ghcr.io is blocked)
	docker build $(if $(UV_IMAGE),--build-arg UV_IMAGE=$(UV_IMAGE)) -t $(IMAGE) .

# Tooling

## uv

uv manages the interpreter, the virtualenv and the lock. pip is never invoked.

```sh
uv init --app --python 3.15 .     # then: no [build-system], `[tool.uv] package = false`, code in src/
uv add fastapi uvicorn uvloop httptools pydantic pydantic-settings 'sqlalchemy[asyncio]' asyncpg alembic httpx 'pyjwt[crypto]'
uv add --dev pytest pytest-asyncio pytest-cov 'testcontainers[postgres]' asgi-lifespan mypy ruff pyyaml types-pyyaml watchfiles
uv sync                      # create/refresh .venv from uv.lock
uv sync --locked             # CI: fail if the lock is stale
uv run <cmd>                 # run inside .venv
uv lock --upgrade-package X  # bump one dependency deliberately
```

- **`.venv` always**, created by uv in the project directory. Never `uv pip install`, never a
  global package, never `source .venv/bin/activate` in instructions — use `uv run`.
- **The newest Python, everywhere: 3.15.** `.python-version`, `requires-python`, ruff's
  `target-version`, mypy's `python_version` and the image's base all agree, so the tests run on
  the interpreter that ships. `[tool.uv] required-version = ">=0.13"` fails early with a clear
  message on a uv too old to provision it.
- **`uv.lock` is committed.** `pyproject.toml` carries lower bounds; the lock carries exact versions.
- Runtime dependencies in `[project.dependencies]`; tooling and test libraries in
  `[dependency-groups] dev`. testcontainers is dev-only.
- **Nothing is installed.** The project is an application (`package = false`): `src/` is put on
  the path by each tool (see `structure.md`), never by `pip install -e`.
- `uv init` puts the author's email into `pyproject.toml`. Remove it in a repository others read.
- To keep a broken transitive version out, use `[tool.uv] constraint-dependencies` with a comment
  saying why and when to remove it (the example pins `opentelemetry-api<1.46` for FastAPI 0.165).

## pyproject.toml

One file configures everything; copy `../assets/example/pyproject.toml`. The parts that matter:

- **ruff** — `select` includes `ANN` (every parameter and return annotated, tests included),
  `ASYNC` (blocking calls in async code), `S`, `B`, `UP`, `FAST`, `PT`, `DTZ` (naive datetimes),
  `TRY`, `PL`. Each `ignore` carries its reason. `known-first-party` lists the package, `tests`
  and `scripts`. ruff also formats; there is no black or isort.
- **mypy** — `strict = true`, `plugins = ["pydantic.mypy"]` with `init_typed`,
  `init_forbid_extra` and `warn_required_dynamic_aliases`; `files = ["src", "tests", "scripts"]`.
  Untyped third-party modules get a narrow override, never a global `ignore_missing_imports`.
- **pytest** — `asyncio_mode = "auto"`, session loop scope, `--strict-markers`,
  `--strict-config`, `filterwarnings = error`, coverage on with a JSON report for the gate.
- **coverage** — branch, `concurrency = ["greenlet", "thread"]`, `fail_under = 90`.

## Makefile

```
make install     uv sync --locked
make check       lint + typecheck + test      <- the gate
make test-unit   no Docker
make run         local service with containers
make serve       the production process, configured from the environment
make image       the production image (see container.md)
make migrate     alembic upgrade head against $DATABASE_URL
make hooks       git config core.hooksPath githooks
```

Every target runs through `uv run`, with `export PYTHONPATH := src` at the top of the Makefile.

## Pre-commit hook

`githooks/pre-commit`, installed by `make hooks`: ruff check, ruff format --check, mypy, unit
tests. A few seconds; the integration tests are CI's job.

## CI

```yaml
- uses: actions/checkout@v4
- uses: astral-sh/setup-uv@v6
  with: { enable-cache: true }
- run: uv sync --locked
- run: make check                          # Docker is on the runner; testcontainers uses it
- run: git diff --exit-code contracts/     # the committed OpenAPI contract is current
```

## Running

- Locally: `make run` — Postgres and a WireMock gateway stub via testcontainers, migrations,
  `uvicorn --reload` on `:8000` (`PORT=` to change it), `/docs` for the UI.
- Production: `make serve` → `src/main.py` → `uvicorn.run("main:create_app", factory=True,
  app_dir="src", log_config=None, proxy_headers=True)`. `log_config=None` keeps the app's own logging format.
  Build the image with `uv sync --locked --no-dev` and run the same command.

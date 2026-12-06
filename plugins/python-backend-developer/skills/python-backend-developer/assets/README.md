# Assets

`example/` is the verified reference service: a complete, runnable FastAPI project whose
`make check` is green. It is the thing to copy.

There are no separate config templates; the files worth copying verbatim are in `example/`
itself, so they cannot drift from the project that proves they work:

| Copy from | For |
| --- | --- |
| `example/pyproject.toml` | Dependencies, dev group, ruff, mypy, pytest, coverage |
| `example/.python-version` | The interpreter uv provisions |
| `example/alembic.ini`, `example/src/migrations/` | Async-aware Alembic, migrations beside the code |
| `example/Makefile` | `check`, `test-unit`, `run`, `serve`, `image`, `migrate`, `hooks` |
| `example/Dockerfile`, `example/.dockerignore` | The production image: multi-stage, slim, non-root, read-only-safe |
| `example/githooks/pre-commit` | The commit-time gate |
| `example/.github/workflows/ci.yml` | `uv sync --locked`, `make check`, contract diff, image build |
| `example/scripts/dev.py` | Local run with testcontainers |
| `example/scripts/coverage_gate.py` | Per-package coverage floor |
| `example/src/error/` | The whole error contract — copy as a unit |
| `example/src/controller/dependencies.py` | The composition root: the provider pattern every feature follows |
| `example/src/config/auth.py`, `example/src/service/auth/`, `example/src/controller/security.py` | Auth0 resource-server authentication — copy as a unit, change the scopes |
| `example/tests/support/` | Containers, typed WireMock client, test settings, signed test tokens, a fake Auth0 key set, problem assertions |

`uv.lock` is committed in `example/`, so `uv sync --locked` reproduces the verified versions.

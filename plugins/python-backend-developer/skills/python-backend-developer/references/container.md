# The container image

Working code: `../assets/example/Dockerfile` and `.dockerignore`. `make image` builds it.

## Shape

```dockerfile
ARG PYTHON_IMAGE=python:3.15-slim-trixie
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13
FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build                 # uv + the lockfile -> /app/.venv
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON_PREFERENCE=only-system UV_PROJECT_ENVIRONMENT=/app/.venv
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=.python-version,target=.python-version \
    uv sync --locked --no-dev
COPY alembic.ini ./
COPY src ./src
RUN python -m compileall -q -j 0 --invalidation-mode unchecked-hash src

FROM ${PYTHON_IMAGE}                          # runtime: no uv, no dev deps, no tests
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home ...
WORKDIR /app
COPY --from=build /app /app
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["python", "src/main.py"]
```

## The rules, and why

- **The newest Python, slim, on the current Debian.** `python:3.15-slim-trixie`, and the project
  targets the same version (`.python-version`, `requires-python`, ruff `target-version`, mypy
  `python_version`), so the tests run on the interpreter that ships. Not Alpine: musl means no
  manylinux wheels, so asyncpg, cryptography and uvloop compile from source. There is no
  distroless image for Python 3.15.
- **Both stages use the same Python image.** The virtualenv's `python` is a symlink to
  `/usr/local/bin/python3.15`, so the venv only works on top of that exact image.
- **Tags track patch releases** (`3.15-slim-trixie`, `uv:0.13`). If builds must be reproducible
  byte for byte, pin by digest and let Renovate bump it.
- **The uv image is a build argument.** Astral publishes the same image to Docker Hub as
  `astral/uv`. Use `make image UV_IMAGE=astral/uv:0.13` where a proxy or Docker Desktop's
  registry policy blocks `ghcr.io`, which happened while building the example.
- **Dependencies are installed from the lockfile alone, before the code is copied.** That layer is
  rebuilt only when `uv.lock` changes. `--locked` fails the build if the lock is stale.
  `--no-dev` leaves out pytest, mypy, ruff and testcontainers.
- **Nothing is installed but dependencies.** The project is `package = false`: `src/` is copied
  and put on `PYTHONPATH`, the same as every other tool sees it.
- **Bytecode is compiled at build time:** `UV_COMPILE_BYTECODE` covers the venv, and `compileall`
  covers `src/` (with `unchecked-hash`, so it stays valid whatever timestamps the copy gives the
  files). The root filesystem is read-only at runtime, so Python could not write `__pycache__`
  anyway, and would otherwise recompile on every start.
- **`.dockerignore` is an allow-list** (`*`, then `!pyproject.toml`, `!uv.lock`,
  `!.python-version`, `!alembic.ini`, `!src/`). A deny-list eventually ships `.env` or `.venv`.
- **A fixed, unprivileged uid (10001), and the code is not writable by it.** That passes a
  Kubernetes `runAsNonRoot` check and `readOnlyRootFilesystem: true`, with all capabilities
  dropped. The service writes nothing to disk, not even `/tmp`.
- **Python is PID 1, with no shell wrapper:** exec-form `CMD`. uvicorn handles SIGTERM itself: it
  stops accepting, drains requests for up to `timeout_graceful_shutdown=20` (inside Kubernetes'
  default 30s grace period), then runs the lifespan shutdown that disposes the pool.
- **`proxy_headers=True` trusts `X-Forwarded-*` only from `FORWARDED_ALLOW_IPS`** (default
  `127.0.0.1`). Set it to the ingress's addresses. Never use `*` on a pod reachable other than
  through the ingress.
- **No `HEALTHCHECK`.** Kubernetes ignores it; the probes are `/health/live` and `/health/ready`.

## Keeping it lean

The example image is **72 MB compressed**: 42 MB is the base image (Debian slim and CPython), 30 MB the
venv and the code.
`uvicorn[standard]` would add `watchfiles`, `websockets`, `pyyaml` and `python-dotenv`, none of
which production uses. Depend on `uvicorn`, `uvloop` and `httptools` instead (uvicorn picks up the
last two by itself), and put `watchfiles` in the dev group for `--reload`.

Check what ships:

```sh
docker run --rm --entrypoint sh invoices:local -c 'ls /app/.venv/lib/python3.15/site-packages'
```

A dev tool there is a dependency declared in the wrong group.

## Migrations

Only with a database; without one, drop `alembic.ini` from the image and there is no Job.
The image carries `alembic.ini` and `src/migrations/`. Run them from the same image, as a separate
step before the rollout (a Kubernetes Job or a Helm pre-upgrade hook), never on application
startup, where every replica would race to run them:

```sh
docker run --rm -e DATABASE_URL=... <image> alembic upgrade head
```

## Verified

The example image was run with `--read-only --user 10001:10001 --cap-drop ALL
--security-opt no-new-privileges` against Postgres 18:
- migrations applied from the image;
- `/health/live` and `/health/ready` answered UP;
- an anonymous `/api/v1/invoices` was a 401 problem with `WWW-Authenticate` and `X-Request-Id`;
- writes to `/app` and `/tmp` failed;
- `docker stop` returned at once, because SIGTERM was handled rather than timed out.

CI builds the image on every push (the `image` job), so a broken Dockerfile or a dependency that
only fails on a clean `--no-dev` install is caught before deploy.

# syntax=docker/dockerfile:1
#
# Two stages. The first has uv and builds the virtualenv; the second is plain python-slim with only
# the virtualenv and src/ copied in - no uv, no dev dependencies, no tests, no build cache.
#
# The tags track the newest patch release of each line; pin them by digest (Renovate does this)
# when builds must be reproducible byte for byte. Both stages use the same Python image, because
# the virtualenv's interpreter is a symlink to /usr/local/bin/python3.15 in that image.
ARG PYTHON_IMAGE=python:3.15-slim-trixie
# Astral publishes the same image to Docker Hub as astral/uv, for networks that block ghcr.io:
# --build-arg UV_IMAGE=astral/uv:0.13
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13

FROM ${UV_IMAGE} AS uv

# ----------------------------------------------------------------------------------------- build
FROM ${PYTHON_IMAGE} AS build

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON_PREFERENCE=only-system \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, from the lockfile alone: this layer is rebuilt only when they change.
# --locked fails the build if pyproject.toml and uv.lock disagree; --no-dev leaves out pytest,
# mypy, ruff and testcontainers.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=.python-version,target=.python-version \
    uv sync --locked --no-dev

COPY alembic.ini ./
COPY src ./src
# The root filesystem is read-only at runtime, so bytecode is compiled now rather than on every
# start. unchecked-hash: valid whatever the files' timestamps end up as in the final stage.
RUN python -m compileall -q -j 0 --invalidation-mode unchecked-hash src

# --------------------------------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE}

# A fixed, unprivileged identity, so a Kubernetes `runAsNonRoot` check can verify it.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
# Owned by root and not writable by the app: nothing at runtime should modify its own code.
COPY --from=build /app /app

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER 10001:10001
EXPOSE 8000

# Python is PID 1 and uvicorn handles SIGTERM itself: it stops accepting, drains in-flight
# requests, then runs the lifespan shutdown. Migrations run from the same image as a separate
# step before the rollout: `docker run <image> alembic upgrade head`.
CMD ["python", "src/main.py"]

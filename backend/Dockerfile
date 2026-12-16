# One image for both the api and the import worker. The api runs the default
# command (migrate + gunicorn); the worker passes its own command, see
# entrypoint.sh.

# ---- Builder: install the locked dependencies into a virtualenv
FROM python:3.12-slim-bookworm AS builder

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
RUN pip install --no-cache-dir uv==0.11.7
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-default-groups

# ---- Runtime
FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends wait-for-it \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    && groupadd --system django && useradd --system --gid django --no-create-home django

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --chown=django:django . /app
RUN chmod 0755 /app/entrypoint.sh

# Set by release.yml so /health shows which build is running.
ARG APP_VERSION=dev
ARG GIT_SHA=""
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION} \
    GIT_SHA=${GIT_SHA}

USER django
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]

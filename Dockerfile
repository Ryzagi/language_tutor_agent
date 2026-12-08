# syntax=docker/dockerfile:1

# One image for the bot's processes: the web process (the default command), the worker and the long-polling bot; the
# README says how each is started. The settings come from the environment at run time: no secret and no .env is ever
# copied in, and .dockerignore keeps them out of the build context as well.

# uv is mounted only while the dependencies install, so it is not part of the image. The same uv as in CI.
FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --gid 10001 coach \
 && useradd --uid 10001 --gid coach --no-create-home --shell /usr/sbin/nologin coach

WORKDIR /app

# The dependencies from uv.lock without the dev group, in a layer rebuilt only when pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

COPY src ./src
COPY supabase/migrations ./supabase/migrations

# The project itself, installed editable from /app/src, so `python -m coach...` imports without PYTHONPATH.
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

USER 10001:10001

EXPOSE 8080
CMD ["python", "-m", "coach.web.app"]

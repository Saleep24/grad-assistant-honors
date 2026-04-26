# syntax=docker/dockerfile:1.7
# ---- builder stage: install deps with uv, cache the wheels ----
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# Copy lockfile first so the deps layer is reused when only code changes
COPY pyproject.toml uv.lock ./

# uv cache mount: downloaded wheels persist across builds → repeat builds
# skip the network entirely. Works with default Docker BuildKit (23+).
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Now bring in source and finish the install
COPY src/ src/
COPY scripts/ scripts/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---- runtime stage: slim image, no uv binary at runtime ----
FROM python:3.12-slim AS runtime

WORKDIR /app

ENV CUDA_VISIBLE_DEVICES=-1 \
    ROCR_VISIBLE_DEVICES=-1 \
    HIP_VISIBLE_DEVICES=-1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    FASTEMBED_CACHE_DIR=/cache/fastembed \
    HF_HOME=/cache/huggingface

# Copy the prepared virtualenv + source from the builder
COPY --from=builder /app /app

EXPOSE 8000

CMD ["uvicorn", "grad_assistant.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

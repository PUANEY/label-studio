# syntax=docker/dockerfile:1.7
# I1 standalone reference inference image (ONNX Runtime CPU). Independent of the
# Label Studio image: no Django, no database client, no Redis, no outbound access.
# Build from services/mzs-inference:  docker build -t mzs-inference:0.1.0 .

FROM python:3.12-slim-bookworm AS build
# uv is pinned to the version that produced uv.lock so `--frozen` resolves identically.
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_HTTP_TIMEOUT=600
WORKDIR /src
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# Locked, hash-verified, production-only install. The build needs the package index
# (or a pre-loaded wheel cache for offline bundles); the runtime never does.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN groupadd --gid 10001 mzs && useradd --uid 10001 --gid mzs --no-create-home --shell /usr/sbin/nologin mzs
COPY --from=build /src/.venv /opt/mzs-inference/venv
COPY models /opt/mzs-inference/models
ENV PATH="/opt/mzs-inference/venv/bin:$PATH" \
    MZS_INFERENCE_MODELS_DIR=/opt/mzs-inference/models \
    MZS_INFERENCE_HOST=0.0.0.0 \
    MZS_INFERENCE_PORT=8090 \
    MZS_INFERENCE_DEVICE=cpu \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8090
# Readiness probe (unauthenticated, loopback inside the container only).
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8090/health/ready', timeout=2).status == 200 else 1)"]
ENTRYPOINT ["mzs-inference"]
CMD ["serve"]

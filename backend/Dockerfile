# =============================================================================
# Agent Observatory — Backend Dockerfile
# Multi-stage build: builder installs deps, runtime image is lean.
# =============================================================================

# ---------------------------------------------------------------------------
# Stage 1: builder — install Python dependencies into a virtual environment
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

WORKDIR /build

# System deps required by clickhouse-driver (native protocol uses lz4/zstd)
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
        liblz4-dev \
        libzstd-dev \
    && rm -rf /var/lib/apt/lists/*

# Create an isolated virtual environment so we can copy it cleanly.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt


# ---------------------------------------------------------------------------
# Stage 2: runtime — minimal image with only what we need to run the server
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

LABEL org.opencontainers.image.title="Agent Observatory Backend"
LABEL org.opencontainers.image.description="FastAPI-based AI Agent observability API"
LABEL org.opencontainers.image.version="0.1.0"

WORKDIR /app

# Copy the pre-built virtual environment from the builder stage.
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy application source files.
COPY main.py database.py models.py schema.sql ./

# Non-root user for least-privilege execution.
RUN groupadd --gid 1001 observatory && \
    useradd  --uid 1001 --gid observatory --shell /bin/bash --create-home observatory
USER observatory

# Expose the uvicorn port.
EXPOSE 8000

# Health check so orchestrators (Docker Compose, Kubernetes) know when the
# service is ready.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

# Run uvicorn in production mode (no --reload).
CMD ["uvicorn", "main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1", \
     "--log-level", "info"]

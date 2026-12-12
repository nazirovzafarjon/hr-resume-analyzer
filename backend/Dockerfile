# Dockerfile for YolLab Backend & Celery Background Workers
# Hardened for Production: Non-root user, minimal base image, health checks
#
# The image is the production one unless built with
# `--build-arg PYTHON_DEPS=dev-deps`, which adds the test and development
# tools of requirements-dev.txt (pytest, ruff, flower...): local test runs and
# docker-compose.yml's flower use that. Production never ships them.
ARG PYTHON_DEPS=runtime-deps

FROM python:3.15-slim AS runtime-deps

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Apply pending Debian security updates (the base image lags behind them), then
# install runtime system libraries (libpq for PostgreSQL driver, curl for Docker health checks).
# Tesseract OCR (Uzbek Latin and Cyrillic, Russian, English) reads scanned or
# photographed vacancy requirement files; app/services/document_reader.py runs
# it in a separate process with memory, CPU and time caps.
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    curl \
    libpq5 \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-rus \
    tesseract-ocr-uzb \
    tesseract-ocr-uzb-cyrl \
    && rm -rf /var/lib/apt/lists/*

# Create unprivileged system user and group (UID/GID 10001)
RUN groupadd -g 10001 appuser && \
    useradd -u 10001 -g appuser -d /app -s /sbin/nologin -c "Application User" appuser

WORKDIR /app

# Install Python dependencies first for efficient layer caching.
# requirements.txt is the hashed lock compiled from requirements.in: every
# package, transitive ones included, at an exact version with its sha256, so
# each build installs the same files and a tampered or swapped download
# (index compromise, a new malicious transitive release) fails the build.
# Wheels only: a package without a wheel for this Python (lxml 6.2.1 on 3.15)
# fails here with its name instead of a source build with no compiler.
COPY requirements.txt .
# The import line loads what the code only reaches at run time (the Celery
# broker transport and result backend, the PostgreSQL driver), so a missing
# dependency of theirs fails the build instead of every worker at start.
RUN pip install --no-cache-dir --require-hashes --no-deps --only-binary=:all: -r requirements.txt \
    && pip check \
    && python -c "import kombu.transport.redis, celery.backends.redis, psycopg, sqlalchemy.dialects.postgresql.psycopg"

# Test and development tools, only with --build-arg PYTHON_DEPS=dev-deps.
FROM runtime-deps AS dev-deps
COPY requirements-dev.txt .
RUN pip install --no-cache-dir --require-hashes --no-deps --only-binary=:all: -r requirements-dev.txt \
    && pip check

FROM ${PYTHON_DEPS} AS app

# pip is only needed to install the dependencies: a running API, worker, beat
# or bot never calls it. Removing it leaves no package manager in the runtime
# image, and with it the copies pip vendors for itself (urllib3, msgpack,
# pkg_resources), which were the image's only Python vulnerabilities.
RUN pip uninstall -y pip

# Create persistent upload directory with appropriate ownership
RUN mkdir -p /app/uploads/profile /app/uploads/resumes && \
    chown -R appuser:appuser /app

# Copy application source code
COPY --chown=appuser:appuser . .

# Run container as unprivileged non-root user
USER appuser

# Expose default API port
EXPOSE 8000

# Container health check using dedicated liveness endpoint
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health/liveness || exit 1

# Default command starts the Uvicorn ASGI server
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

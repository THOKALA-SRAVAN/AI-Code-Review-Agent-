# ── Stage 1: dependency builder ──────────────────────────────────────────────
FROM python:3.11-slim AS builder

WORKDIR /build

# gcc + libpq-dev are needed to compile psycopg2-binary's C extension
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install deps into an isolated venv so only the venv is copied to runtime
COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip --no-cache-dir \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt


# ── Stage 2: runtime image ────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# tini: PID-1 init that forwards signals correctly so Ctrl-C / SIGTERM work
# libpq5: runtime shared library required by psycopg2
RUN apt-get update \
    && apt-get install -y --no-install-recommends tini libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Non-root user — defence-in-depth; matches UID 1001 in most container runtimes
RUN useradd --no-create-home --no-log-init --uid 1001 --gid 0 appuser

# Copy the pre-built virtual environment from builder (no compiler needed)
COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

# Copy only the application package — tests, docs, and config stay outside
COPY app/ ./app/

RUN chown -R appuser:root /app && chmod -R g=u /app

USER appuser

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Prevent Python from writing .pyc files owned by root
    PYTHONPYCACHEPREFIX=/tmp/pycache

EXPOSE 8000

# Probe the /health endpoint; give the app 30 s to initialise before first check
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c \
        "import urllib.request, sys; \
         r = urllib.request.urlopen('http://localhost:8000/health', timeout=8); \
         sys.exit(0 if r.status == 200 else 1)"

# tini as PID 1 → clean signal forwarding to uvicorn
ENTRYPOINT ["tini", "--"]

# Use exec form (no shell) so SIGTERM reaches uvicorn directly
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1", \
     "--log-level", "info", \
     "--no-access-log"]

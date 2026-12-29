FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBIAN_FRONTEND=noninteractive \
    PORT=8000

# ── System deps (OpenCV, MIME, health) ─────────────────────────────
RUN apt-get update && apt-get install -y \
    libgl1 \
    libglib2.0-0 \
    libmagic1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# ── Install uv (version that wrote uv.lock) ─────────────────────────
RUN pip install --no-cache-dir uv==0.11.32

# ── Install locked production dependencies ────────────────────────
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PATH="/app/.venv/bin:${PATH}"

# ── Copy application code ─────────────────────────────────────────
COPY backend/ /app/backend/

# ── Working directory ─────────────────────────────────────────────
WORKDIR /app/backend

EXPOSE 8000

# ── Health check (Cloud Run uses /health) ─────────────────────────
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -sf http://localhost:${PORT}/health || exit 1

# ── Start FastAPI (reads $PORT from env, Cloud Run injects it) ────
CMD uvicorn app.api:app --host 0.0.0.0 --port ${PORT}

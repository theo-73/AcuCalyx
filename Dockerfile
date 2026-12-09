# =====================================================================
# AcuCalyx™ v2.1 — Production Container Image
# Clinical Decision Support System for Percutaneous Nephrolithotomy (PCNL)
# Multi-Stage, Non-Root, HIPAA & FDA Premarket Cybersecurity Compliant
# =====================================================================

# =====================================================================
# Stage 1: Frontend Asset & TypeScript Build
# =====================================================================
FROM node:22-slim AS frontend-builder

WORKDIR /frontend
COPY app/frontend/package.json app/frontend/package-lock.json* /frontend/
RUN npm ci
COPY app/frontend/ /frontend/
RUN npm run typecheck && npm run build

# =====================================================================
# Stage 2: Python Dependency & Package Builder
# =====================================================================
FROM python:3.11-slim AS python-builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt pyproject.toml /build/
COPY src/ /build/src/
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir --upgrade pip && \
    /opt/venv/bin/pip install --no-cache-dir -r requirements.txt && \
    /opt/venv/bin/pip install --no-cache-dir --no-deps .

# =====================================================================
# Stage 3: Production Non-Root Runtime Image
# =====================================================================
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive \
    ACUCALYX_ENV=production \
    ACUCALYX_SERVE_DIST=1 \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN groupadd -r acucalyx && useradd -r -g acucalyx -d /app -s /sbin/nologin acucalyx

COPY --from=python-builder /opt/venv /opt/venv
COPY src/ /app/src/
COPY app/ /app/app/
COPY --from=frontend-builder /frontend/dist /app/app/frontend/dist
COPY configs/ /app/configs/
COPY ops/ /app/ops/
COPY data/ /app/data/

RUN mkdir -p /app/data/cases && chown -R acucalyx:acucalyx /app

USER acucalyx
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

CMD ["python", "-m", "uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

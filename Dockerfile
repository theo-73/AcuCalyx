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
COPY app/frontend/package*.json /frontend/
RUN npm install --no-audit --no-fund
COPY app/frontend/ /frontend/
RUN npm run typecheck && npm run build

# =====================================================================
# Stage 2: Python Dependency & Package Builder
# =====================================================================
FROM python:3.11-slim AS python-builder

ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Build editable metadata rooted at /app so BASE_DIR and volume mounts resolve to /app/data
WORKDIR /app
COPY requirements.txt pyproject.toml README.md /app/
COPY src/ /app/src/
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir --upgrade pip && \
    if [ "$(uname -m)" = "x86_64" ] && [ -n "${TORCH_INDEX_URL}" ]; then \
        /opt/venv/bin/pip install --no-cache-dir --index-url "${TORCH_INDEX_URL}" "torch>=2.1.0"; \
    fi && \
    /opt/venv/bin/pip install --no-cache-dir -r requirements.txt && \
    /opt/venv/bin/pip install --no-cache-dir --no-deps --no-build-isolation -e .

# =====================================================================
# Stage 3: Production Non-Root Runtime Image
# =====================================================================
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive \
    ACUCALYX_ENV=production \
    ACUCALYX_SERVE_DIST=1 \
    PYTHONPATH="/app/src:/app" \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN groupadd -g 1000 acucalyx && \
    useradd -u 1000 -g acucalyx -d /app -s /sbin/nologin acucalyx

COPY --from=python-builder /opt/venv /opt/venv
COPY README.md pyproject.toml /app/
COPY src/ /app/src/
COPY app/ /app/app/
COPY --from=frontend-builder /frontend/dist /app/app/frontend/dist
COPY configs/ /app/configs/
COPY ops/ /app/ops/
COPY data/ /app/data/

RUN mkdir -p /app/data/cases \
        /app/data/usability_sessions \
        /app/data/raw \
        /app/data/processed \
        /app/data/outputs && \
    chown -R acucalyx:acucalyx /app

USER acucalyx
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

CMD ["python", "-m", "uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

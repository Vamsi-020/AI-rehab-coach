# Stage 1 — Build React/Vite production bundle (same-origin /api/v1)
FROM node:20-alpine AS frontend-builder

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./

ARG VITE_API_BASE_URL=/api/v1
ARG VITE_MEDIAPIPE_WASM_URL=
ARG VITE_MEDIAPIPE_MODEL_URL=

ENV VITE_API_BASE_URL=$VITE_API_BASE_URL \
    VITE_MEDIAPIPE_WASM_URL=$VITE_MEDIAPIPE_WASM_URL \
    VITE_MEDIAPIPE_MODEL_URL=$VITE_MEDIAPIPE_MODEL_URL

RUN npm run build

# Stage 2 — Single FastAPI + Uvicorn runtime serving both /api/* and built frontend/dist
FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8000

WORKDIR /app

# Create non-root runtime user
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ ./backend/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# Ensure runtime files are owned by non-root user (never copy .env or credentials.json into image)
RUN rm -f backend/.env backend/credentials.json && \
    chown -R appuser:appgroup /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", 8000)}/api/health', timeout=3)" || exit 1

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]

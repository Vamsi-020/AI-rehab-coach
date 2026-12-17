# Stage 1 — Build React/Vite production bundle
FROM node:20-alpine AS builder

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

# Stage 2 — Serve built static files with hardened Nginx config
FROM nginx:alpine

COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/frontend/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]

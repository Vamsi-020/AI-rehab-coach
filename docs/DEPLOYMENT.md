# Production Deployment Guide — AI Rehabilitation Coach

## 1. Required Production Environment Variables

### Backend (`backend/.env` or hosting secret manager)
- `ENVIRONMENT=production`
- `DEBUG=False`
- `HOST=0.0.0.0` (when running in containers or cloud services)
- `PORT=8000`
- `TRUST_PROXY_HEADERS=True` (only when behind Nginx / load balancer / cloud proxy)
- `JWT_SECRET_KEY=<64-char random hex secret>` (must be >= 32 characters; startup fails fast on placeholder or short keys)
- `ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `BACKEND_CORS_ORIGINS=["https://your-frontend-domain.com"]` (wildcard `*` is blocked in production)
- `MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?retryWrites=true&w=majority` (`localhost` is blocked in production)
- `MONGODB_DB_NAME=ai_rehab_coach`

### Frontend (Vite build-time variables)
- `VITE_API_BASE_URL=https://your-backend-domain.com/api/v1` (or `/api/v1` when using a same-origin reverse proxy like `frontend/nginx.conf`)
- Optional air-gapped overrides:
  - `VITE_MEDIAPIPE_WASM_URL` (defaults to pinned `@mediapipe/tasks-vision@1.0.1/wasm` CDN)
  - `VITE_MEDIAPIPE_MODEL_URL` (defaults to official Google Storage `pose_landmarker_lite.task`)

---

## 2. MongoDB Atlas Checklist
1. Confirm network access allowlist includes your production server outbound IP(s) and TLS is active.
2. Never delete or re-seed production collections arbitrarily; run read-only health verification first:
   - `GET /api/health` -> `200 OK`
   - `GET /api/v1/health/db` -> `"status": "connected"` (error internals are automatically redacted in production mode).
3. Keep database credentials out of git (`.gitignore` excludes `.env`, `.env.*`, and `credentials.json`).

---

## 3. Manual Production Build & Startup Commands

### Backend (uvicorn)
```powershell
.\backend\venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --proxy-headers
```

### Frontend (static dist build)
```powershell
npm --prefix frontend run build
npm --prefix frontend run preview
```

### Docker Build Reference
- Backend image (`backend/Dockerfile`): builds from repo root `docker build -f backend/Dockerfile -t ai-rehab-backend .`
- Frontend image (`frontend/Dockerfile`): builds from repo root `docker build -f frontend/Dockerfile -t ai-rehab-frontend .`

---

## 4. Browser & Clinical Feature Verification Checklist Before Launch
1. Verify HTTPS origin serves webcam permissions cleanly (`Permissions-Policy: camera=(self), microphone=()`).
2. Confirm MediaPipe WASM (`@mediapipe/tasks-vision@1.0.1`) and pose model load cleanly in production preview without `DEV DEBUG` overlays or `[REHAB DEBUG]` logs.
3. Verify login routing for `admin`, `physiotherapist`/`therapist`, and `patient`.
4. Confirm Shoulder Abduction, Shoulder External Rotation, AI Voice Guidance ON/OFF switch, session saving, and PDF downloads in Chrome/Edge over HTTPS.

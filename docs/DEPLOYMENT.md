# Production Deployment Guide — AI Rehabilitation Coach

## 1. Unified Single-Service Architecture (Render + MongoDB Atlas)

The entire application deploys as **one Render Web Service** under **one HTTPS URL** (`https://<service>.onrender.com`):

1. **Frontend (React 19 + Vite 8):** Built into static assets (`frontend/dist`) during the Docker build with `VITE_API_BASE_URL=/api/v1` (same-origin requests, no CORS overhead).
2. **Backend (FastAPI + Uvicorn):** Serves `/api/health`, `/api/v1/*`, `/assets/*`, static files (`/favicon.svg`), and SPA fallback routing (`index.html`) from one process bound to `0.0.0.0:$PORT` with `--proxy-headers`.
3. **Database (MongoDB Atlas — `ai_rehab_coach`):** External managed cluster connected over TLS with startup index initialization.

---

## 2. Required Production Environment Variables (Render Dashboard)

Configure these on the single Render Web Service (`render.yaml`):

- `ENVIRONMENT=production`
- `DEBUG=False`
- `HOST=0.0.0.0`
- `PORT=8000` (Render injects runtime `$PORT` automatically)
- `TRUST_PROXY_HEADERS=True`
- `LOG_LEVEL=INFO`
- `JWT_SECRET_KEY=<64-char random hex secret>` (`>= 32` characters; generate via `python -c "import secrets; print(secrets.token_hex(32))"`)
- `ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `BACKEND_CORS_ORIGINS=[]` (same-origin requests do not require cross-origin CORS; wildcard `*` and localhost are blocked in production)
- `MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?retryWrites=true&w=majority` (`localhost` is rejected in production mode)
- `MONGODB_DB_NAME=ai_rehab_coach`

Optional frontend Vite build overrides (`frontend/.env.example`):
- `VITE_API_BASE_URL=/api/v1`
- `VITE_MEDIAPIPE_WASM_URL` / `VITE_MEDIAPIPE_MODEL_URL` (for self-hosted air-gapped assets)

---

## 3. Deploying on Render

1. Confirm `cluster0.mosvewr.mongodb.net` (`ai_rehab_coach`) Network Access permits Render outbound IPs and TLS is enabled.
2. Push repository `Vamsi-020/AI-rehab-coach` (`main`) with `render.yaml` and `backend/Dockerfile`.
3. In Render: **New + → Blueprint** (or **Web Service**):
   - Runtime: **Docker**
   - Dockerfile Path: `./backend/Dockerfile`
   - Docker Build Context Directory: `.`
   - Health Check Path: `/api/health`
4. Set secret environment variables (`MONGODB_URI`, `JWT_SECRET_KEY`) in Render Environment settings and trigger deploy.
5. Verify the single deployed HTTPS domain (`https://<your-app>.onrender.com`):
   - `GET https://<your-app>.onrender.com/` → React app HTML (`200 OK`)
   - `GET https://<your-app>.onrender.com/api/health` → `{"status":"ok",...}` (`200 OK`)
   - `GET https://<your-app>.onrender.com/api/v1/health/db` → `{"status":"connected",...}` (`200 OK`, internal diagnostics redacted in production)

### Local Single-Service Production Simulation
```powershell
npm --prefix frontend run build
.\backend\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --proxy-headers
```
Then open `http://127.0.0.1:8000` in your browser to verify both the React frontend and `/api/*` endpoints from one origin.

---

## 4. Go-Live Verification Checklist
1. Confirm HTTPS serves `Permissions-Policy: camera=(self), microphone=(self), geolocation=()` and `Strict-Transport-Security`.
2. Verify `shoulder-abduction-scapular` and `shoulder-external-rotation` are active (`is_active: true`) in MongoDB Atlas.
3. Confirm MediaPipe WASM (`@mediapipe/tasks-vision@1.0.1`) and pose model load cleanly over HTTPS with zero `DEV DEBUG` overlays or `[REHAB DEBUG]` logs.
4. Test `admin`, `physiotherapist`/`therapist`, and `patient` login, role routing, live webcam tracking, bilingual voice coaching, session persistence, and PDF downloads on the deployed HTTPS URL.

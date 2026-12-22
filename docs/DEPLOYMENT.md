# Production Deployment Guide — AI Rehabilitation Coach

## 1. Unified Single-Service Architecture (Docker + Supabase PostgreSQL 17)

The entire application deploys as **one unified web service container** (`backend/Dockerfile`) under **one HTTPS URL**:

1. **Frontend (React 19 + Vite 8):** Built into static assets (`frontend/dist`) during the Docker build (`backend/Dockerfile`) with `VITE_API_BASE_URL=/api/v1` (same-origin requests, zero CORS overhead).
2. **Backend (FastAPI + Uvicorn):** Serves `/api/health`, `/api/v1/*`, `/assets/*`, static files (`/favicon.svg`), and SPA fallback routing (`index.html`) from one process bound to `0.0.0.0:$PORT` with `--proxy-headers`.
3. **Database (Supabase PostgreSQL 17):** External managed PostgreSQL cluster accessed via SQLAlchemy 2.x + `psycopg` async over TLS (`sslmode=require`), managed with Alembic migrations (`backend/alembic/`) and Row Level Security enabled on all `public` schema tables. *(Historical note: prior releases used MongoDB Atlas `ai_rehab_coach`; see `backend/app/scripts/migrate_mongo_to_postgres.py` for the non-destructive ETL utility.)*

---

## 2. Required Production Environment Variables

Configure these on your production container or Docker runtime environment:

- `ENVIRONMENT=production`
- `DEBUG=False`
- `HOST=0.0.0.0`
- `PORT=8000` (or platform-injected runtime `$PORT`)
- `TRUST_PROXY_HEADERS=True`
- `LOG_LEVEL=INFO`
- `JWT_SECRET_KEY=<64-char random hex secret>` (`>= 32` characters; generate via `python -c "import secrets; print(secrets.token_hex(32))"`)
- `ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `BACKEND_CORS_ORIGINS=[]` (same-origin requests do not require cross-origin CORS; wildcard `*` and localhost are blocked in production)
- `DATABASE_URL=postgresql://rehab_app_user.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require` (restricted runtime role; `localhost` and `sqlite` URLs are rejected in production mode)
- `DATABASE_POOL_SIZE=10`
- `DATABASE_MAX_OVERFLOW=20`
- `DATABASE_TIMEOUT_SECONDS=10`

Keep privileged migration credentials (`DATABASE_MIGRATION_URL`) separate from runtime web containers and run Alembic migrations from controlled administrative environments only.

Optional frontend Vite build overrides (`frontend/.env.example`):
- `VITE_API_BASE_URL=/api/v1`
- `VITE_MEDIAPIPE_WASM_URL` / `VITE_MEDIAPIPE_MODEL_URL` (for self-hosted air-gapped assets)

---

## 3. Container Build & Verification

1. Verify Supabase PostgreSQL schema migrations are at head with RLS enabled:
   ```powershell
   .\backend\venv\Scripts\alembic.exe -c backend/alembic.ini upgrade head
   ```
2. Build and run the single-service container using `backend/Dockerfile` with repository root (`.`) as Docker build context:
   ```bash
   docker build -f backend/Dockerfile -t ai-rehab-coach .
   ```
3. Configure runtime secrets (`DATABASE_URL`, `JWT_SECRET_KEY`) securely in your container environment.
4. Verify the deployed HTTPS endpoints:
   - `GET https://<your-app-domain>/` → React app HTML (`200 OK`)
   - `GET https://<your-app-domain>/api/health` → `{"status":"ok",...}` (`200 OK`)
   - `GET https://<your-app-domain>/api/v1/health/db/postgres` → `{"status":"connected",...}` (`200 OK`, internal diagnostics redacted in production)

### Local Single-Service Production Simulation
```powershell
npm --prefix frontend run build
.\backend\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --proxy-headers
```
Then open `http://127.0.0.1:8000` in your browser to verify both the React frontend and `/api/*` endpoints from one origin.

---

## 4. Go-Live Verification Checklist
1. Confirm HTTPS serves `Permissions-Policy: camera=(self), microphone=(self), geolocation=()` and `Strict-Transport-Security`.
2. Confirm the intended rehabilitation exercises have the desired `is_active` status in Supabase PostgreSQL before patient onboarding.
3. Confirm MediaPipe WASM (`@mediapipe/tasks-vision@1.0.1`) and pose model load cleanly over HTTPS with zero `DEV DEBUG` overlays or `[REHAB DEBUG]` logs.
4. Test `admin`, `physiotherapist`/`therapist`, and `patient` login, role routing, live webcam tracking, bilingual voice coaching, session persistence, and PDF downloads on the deployed HTTPS URL.

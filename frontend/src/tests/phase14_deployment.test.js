/**
 * Phase 14 — Frontend Production Deployment Preparation Tests.
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { resolveApiBaseUrl } from '../api/client.js';
import { WASM_URL, MODEL_URL } from '../services/poseDetectionService.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_ROOT = path.resolve(__dirname, '../..');

let passed = 0;
let failed = 0;

function assert(condition, label) {
  if (condition) {
    console.log(`  [PASS] ${label}`);
    passed++;
  } else {
    console.error(`  [FAIL] ${label}`);
    failed++;
  }
}

console.log('\n--- Running Phase 14 Production Deployment Readiness Tests ---\n');

// 1. API URL resolution
assert(
  resolveApiBaseUrl() === 'http://127.0.0.1:8000/api/v1',
  'resolveApiBaseUrl preserves localhost API fallback in Node/dev environments'
);

const clientSrc = fs.readFileSync(path.resolve(FRONTEND_ROOT, 'src/api/client.js'), 'utf8');
assert(
  clientSrc.includes("replace(/\\/+$/, '')") && clientSrc.includes('window.location.origin'),
  'client.js trims trailing slashes and supports same-origin production API fallback'
);

// 2. Pinned MediaPipe WASM URL & model URL
assert(
  !WASM_URL.includes('@latest') && WASM_URL.includes('@1.0.1/wasm'),
  'MediaPipe WASM URL is pinned to package version 1.0.1 instead of @latest'
);
assert(
  MODEL_URL.includes('pose_landmarker_lite.task'),
  'MediaPipe PoseLandmarker lite model URL is configured'
);

// 3. Static asset, favicon, Vite chunking & deployment manifests
assert(
  fs.existsSync(path.resolve(FRONTEND_ROOT, 'public/favicon.svg')),
  'frontend/public/favicon.svg exists so /favicon.svg does not 404 in production'
);
assert(
  fs.existsSync(path.resolve(FRONTEND_ROOT, '.env.example')) &&
    fs.existsSync(path.resolve(FRONTEND_ROOT, 'Dockerfile')) &&
    fs.existsSync(path.resolve(FRONTEND_ROOT, 'nginx.conf')) &&
    !fs.existsSync(path.resolve(FRONTEND_ROOT, 'vercel.json')),
  'Frontend .env.example, Dockerfile, and nginx.conf exist without separate vercel.json'
);

const backendDockerfile = fs.readFileSync(path.resolve(FRONTEND_ROOT, '../backend/Dockerfile'), 'utf8');
assert(
  backendDockerfile.includes('VITE_API_BASE_URL=/api/v1') &&
    backendDockerfile.includes('backend.main:app') &&
    !fs.existsSync(path.resolve(FRONTEND_ROOT, '..', 'render.yaml')),
  'Single-service backend/Dockerfile builds frontend + API without obsolete render.yaml'
);

const viteConfigSrc = fs.readFileSync(path.resolve(FRONTEND_ROOT, 'vite.config.js'), 'utf8');
assert(
  viteConfigSrc.includes('sourcemap: false') &&
    viteConfigSrc.includes('vendor-mediapipe') &&
    viteConfigSrc.includes('vendor-react'),
  'vite.config.js disables source maps in prod and splits vendor-react and vendor-mediapipe chunks'
);

console.log(`\n============================================================`);
console.log(`Phase 14 Deployment Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

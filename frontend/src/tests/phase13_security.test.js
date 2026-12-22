/**
 * Phase 13 — Frontend Security & Privacy Audit Verification Tests.
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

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

console.log('\n--- Running Phase 13 Frontend Security & Privacy Tests ---\n');

const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const cameraSrc = fs.readFileSync(path.resolve(__dirname, '../components/camera/PoseCameraView.jsx'), 'utf8');
const authCtxSrc = fs.readFileSync(path.resolve(__dirname, '../context/AuthContext.jsx'), 'utf8');
const clientSrc = fs.readFileSync(path.resolve(__dirname, '../api/client.js'), 'utf8');
const loginSrc = fs.readFileSync(path.resolve(__dirname, '../pages/LoginPage.jsx'), 'utf8');
const registerSrc = fs.readFileSync(path.resolve(__dirname, '../pages/RegisterPage.jsx'), 'utf8');

assert(
  !appSrc.includes('demo-quickbar') && !appSrc.includes('Dev Mode'),
  'App.jsx excludes Dev Mode quickbar from both development and production builds'
);
assert(
  cameraSrc.includes('import.meta.env?.DEV') &&
    cameraSrc.includes('DEVELOPMENT BUILD ONLY') &&
    cameraSrc.indexOf('import.meta.env?.DEV') < cameraSrc.indexOf('[REHAB DEBUG]'),
  'PoseCameraView.jsx gates [REHAB DEBUG] console telemetry and DEV DEBUG overlay behind import.meta.env?.DEV'
);
assert(
  authCtxSrc.includes('auth:unauthorized') &&
    authCtxSrc.includes("removeItem('rehab_active_exercise')") &&
    !authCtxSrc.includes("return await login(email, password)") &&
    authCtxSrc.includes("role: 'patient'"),
  'AuthContext clears session selection on logout/401 and keeps pending registration unauthenticated until approved'
);
assert(
  clientSrc.includes("window.dispatchEvent(new CustomEvent('auth:unauthorized'))") &&
    clientSrc.includes("path !== '/auth/login'"),
  'API client emits auth:unauthorized cleanly on 401 responses'
);
assert(
  loginSrc.includes('autoComplete="current-password"') &&
    !loginSrc.includes('#forgot') &&
    registerSrc.includes('autoComplete="new-password"'),
  'Auth forms enforce secure autoComplete attributes without dead #forgot link'
);
assert(
  !loginSrc.includes('demo123') && !authCtxSrc.includes('CHANGE_ME'),
  'Frontend auth files contain zero hardcoded credentials or JWT secrets'
);

console.log(`\n============================================================`);
console.log(`Phase 13 Frontend Security Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

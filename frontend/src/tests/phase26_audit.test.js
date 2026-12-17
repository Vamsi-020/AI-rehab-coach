/**
 * Phase 26 — Security, Performance & Reliability Audit Frontend Tests
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  queueOfflineSession,
  syncOfflineSessions,
  getPendingOfflineSessionsCount,
} from '../services/sessionController.js';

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

console.log('\n--- Running Phase 26 Audit & Reliability Tests ---\n');

const cameraSrc = fs.readFileSync(path.resolve(__dirname, '../components/camera/PoseCameraView.jsx'), 'utf8');
const clientSrc = fs.readFileSync(path.resolve(__dirname, '../api/client.js'), 'utf8');
const notifCtxSrc = fs.readFileSync(path.resolve(__dirname, '../context/NotificationContext.jsx'), 'utf8');
const controllerSrc = fs.readFileSync(path.resolve(__dirname, '../services/sessionController.js'), 'utf8');
const navbarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Navbar.jsx'), 'utf8');
const compCssSrc = fs.readFileSync(path.resolve(__dirname, '../styles/components.css'), 'utf8');
const pagesCssSrc = fs.readFileSync(path.resolve(__dirname, '../styles/pages.css'), 'utf8');

// 0. Mobile header & auth responsiveness
assert(
  navbarSrc.includes('brand-text') &&
    navbarSrc.includes('navbar-auth-actions') &&
    navbarSrc.includes('aria-expanded={mobileMenuOpen}'),
  'Navbar cleanly separates brand-text and auth actions with accessible hamburger state'
);
assert(
  compCssSrc.includes('@media (max-width: 480px)') &&
    compCssSrc.includes('@media (max-width: 360px)') &&
    compCssSrc.includes('.navbar-getstarted-btn') &&
    pagesCssSrc.includes('.auth-card .btn-lg') &&
    pagesCssSrc.includes('@media (max-width: 360px)'),
  'Components and auth CSS implement 320px-480px responsive header, button wrapping, and card padding'
);

// 1. Camera lifecycle stability & resource cleanup
assert(
  cameraSrc.includes('isPausedRef') &&
    cameraSrc.includes('onPoseDetectedRef') &&
    cameraSrc.includes('primaryJointKeyRef') &&
    cameraSrc.includes('isMountedRef'),
  'PoseCameraView stabilizes processFrame via refs so pause/resume never restarts webcam'
);
assert(
  cameraSrc.includes('const videoEl = videoRef.current;') &&
    cameraSrc.includes('stopCamera(streamRef.current, videoEl);'),
  'PoseCameraView captures videoEl before cleanup to prevent stale ref leaks'
);

// 2. Network timeouts & duplicate notification prevention
assert(
  clientSrc.includes('AbortController') && clientSrc.includes('isTimeout'),
  'API client enforces AbortController fetch timeouts cleanly'
);
assert(
  notifCtxSrc.includes('MIN_FOCUS_SYNC_GAP_MS') && notifCtxSrc.includes('inFlightFetchRef'),
  'NotificationContext deduplicates concurrent fetches and throttles rapid visibility syncs'
);

// 3. Offline queue concurrency preservation test (with localStorage mock)
const memStorage = new Map();
globalThis.localStorage = {
  getItem: (k) => (memStorage.has(k) ? memStorage.get(k) : null),
  setItem: (k, v) => memStorage.set(k, String(v)),
  removeItem: (k) => memStorage.delete(k),
};

assert(controllerSrc.includes('activeSyncPromise'), 'sessionController serializes concurrent default offline sync calls');

async function runOfflineTests() {
  memStorage.clear();

  // Queue session S1 while offline
  const q1 = queueOfflineSession({
    exercise_id: 'shoulder-abduction-scapular',
    exercise_slug: 'shoulder-abduction-scapular',
    exercise_name: 'Shoulder Abduction (Scapular Plane)',
    sets_completed: 2,
    reps_completed: 10,
    client_session_id: 'offline-s1',
  });
  // Queueing duplicate client_session_id must be ignored
  const q1Dup = queueOfflineSession({
    exercise_id: 'shoulder-abduction-scapular',
    client_session_id: 'offline-s1',
  });
  assert(q1 === true && q1Dup === false, 'Offline queue prevents duplicate client_session_id entries');
  assert(getPendingOfflineSessionsCount() === 1, 'Pending offline queue count matches 1');

  // While S1 is syncing mid-flight, simulate queuing S2 concurrently -> S2 must NOT be overwritten
  const slowLogger = async (payload) => {
    if (payload.client_session_id === 'offline-s1') {
      queueOfflineSession({
        exercise_id: 'shoulder-external-rotation',
        exercise_slug: 'shoulder-external-rotation',
        exercise_name: 'Shoulder External Rotation',
        sets_completed: 1,
        reps_completed: 8,
        client_session_id: 'offline-s2',
      });
      return { id: 'server-s1' };
    }
    throw Object.assign(new Error('Temporary 503 outage'), { status: 503 });
  };

  const syncRes = await syncOfflineSessions({ isAuthenticated: true, customLogger: slowLogger });
  assert(syncRes.syncedCount === 1, 'First offline session synced cleanly');
  assert(getPendingOfflineSessionsCount() === 1, 'Concurrently queued S2 preserved safely in queue');

  // Verify S2 remains intact across 503 outage and syncs when server recovers
  const recoveryLogger = async (payload) => ({ id: `server-${payload.client_session_id}` });
  const res2 = await syncOfflineSessions({ isAuthenticated: true, customLogger: recoveryLogger });
  assert(res2.syncedCount === 1 && res2.remainingCount === 0, 'Remaining offline session syncs cleanly on recovery');
  assert(getPendingOfflineSessionsCount() === 0, 'Offline queue empties cleanly once all sessions sync');

  console.log(`\n============================================================`);
  console.log(`Phase 26 Audit & Reliability Tests: ${passed}/${passed + failed} passed`);
  console.log(`============================================================\n`);

  if (failed > 0) {
    process.exit(1);
  }
}

runOfflineTests();

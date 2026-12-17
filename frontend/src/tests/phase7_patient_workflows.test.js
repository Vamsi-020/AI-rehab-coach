/**
 * Phase 7 — Critical Bug Fixes & Patient Workflow Completion Tests.
 *
 * Verifies:
 * 1. All 6 seeded exercise definitions (thresholds, primary joints, directions, techniqueTips, rep lifecycles)
 * 2. Unknown exercise handling (no silent fallback to knee-flexion)
 * 3. Exercise selection payload, navigation persistence, and session configuration
 * 4. SessionController: real exercise ID persistence, nullable missing metrics, zero-movement refusal,
 *    multi-set progression, and duplicate submission prevention
 * 5. PatientDashboard: absence of hardcoded placeholder metrics/notes & real API/notification derivation
 * 6. ExerciseSessionPage: multi-set progression, technique tips, and no hardcoded knee-flexion defaults
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  SEEDED_EXERCISE_SLUGS,
  ACTIVE_EXERCISE_SLUGS,
  INACTIVE_EXERCISE_SLUGS,
  getExerciseDefinition,
  isSupportedExercise,
  isExerciseActive,
  resolveSessionConfig,
} from '../services/exerciseDefinitions.js';
import { createExerciseAnalyzer } from '../services/exerciseAnalyzer.js';
import { createRepCounter } from '../services/repCounter.js';
import { createMovementQualityAnalyzer } from '../services/movementQualityAnalyzer.js';
import {
  SessionController,
  createSessionController,
  syncOfflineSessions,
} from '../services/sessionController.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

if (typeof global.performance === 'undefined') {
  let _t = 1000;
  global.performance = { now: () => (_t += 500) };
}
if (typeof global.localStorage === 'undefined') {
  const _store = {};
  global.localStorage = {
    getItem: (k) => _store[k] ?? null,
    setItem: (k, v) => { _store[k] = String(v); },
    removeItem: (k) => { delete _store[k]; },
  };
}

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

function makePoseForDefinition(def) {
  const byName = {};
  const names = new Set([
    ...(def.requiredLandmarks || []),
    ...(def.sideRequiredLandmarks?.left || []),
    ...(def.sideRequiredLandmarks?.right || []),
    'leftHip',
    'rightHip',
  ]);
  for (const n of names) {
    byName[n] = { x: 0.5, y: 0.5, z: 0, visibility: 0.95, isValid: true };
  }
  return { byName, landmarks: [] };
}

console.log('\n--- Running Phase 7 Patient Workflow & Exercise Mapping Tests ---\n');

// 1. Reversible catalog check (2 active shoulder exercises + 6 preserved biomechanics definitions)
console.log('1. Testing active shoulder catalog (2 active) and preserved exercise definitions (6 total)...');
assert(SEEDED_EXERCISE_SLUGS.length === 6, 'All 6 seeded exercise definitions preserved reversibly in code');
assert(
  ACTIVE_EXERCISE_SLUGS.length === 2 &&
    ACTIVE_EXERCISE_SLUGS.includes('shoulder-abduction-scapular') &&
    ACTIVE_EXERCISE_SLUGS.includes('shoulder-external-rotation'),
  'Exactly 2 active shoulder exercises configured'
);
assert(INACTIVE_EXERCISE_SLUGS.length === 4, 'Exactly 4 exercises marked temporarily inactive');
assert(isExerciseActive('shoulder-abduction-scapular') === true, 'shoulder-abduction-scapular is active');
assert(isExerciseActive('shoulder-external-rotation') === true, 'shoulder-external-rotation is active');
for (const inactiveSlug of INACTIVE_EXERCISE_SLUGS) {
  assert(isExerciseActive(inactiveSlug) === false, `${inactiveSlug} is inactive for new sessions/prescriptions`);
  const blockedConfig = resolveSessionConfig({ exercise_slug: inactiveSlug, exercise_id: inactiveSlug });
  assert(
    blockedConfig.valid === false && blockedConfig.reason === 'inactive_exercise',
    `resolveSessionConfig blocks starting ${inactiveSlug}`
  );
}
const activeSessionConfig = resolveSessionConfig({
  exercise_slug: 'shoulder-abduction-scapular',
  exercise_id: 'shoulder-abduction-scapular',
});
assert(activeSessionConfig.valid === true, 'resolveSessionConfig allows active shoulder exercise');

for (const slug of SEEDED_EXERCISE_SLUGS) {
  const def = getExerciseDefinition(slug);
  assert(def !== null && def.id === slug, `Definition exists for ${slug}`);
  assert(isSupportedExercise(slug) === true, `isSupportedExercise('${slug}') === true`);
  assert(Array.isArray(def.techniqueTips) && def.techniqueTips.length >= 3, `${slug} has techniqueTips`);

  const analyzer = createExerciseAnalyzer(slug, { preferredSide: 'left', smoothingAlpha: 1.0 });
  const counter = createRepCounter(slug, {
    consecutiveFramesToTransition: 1,
    minRepDurationMs: 0,
    cooldownMs: 0,
  });
  const pose = makePoseForDefinition(def);
  const joint = def.primaryJoints[0];
  const sAng = def.startingPosition.angle;
  const tAng = def.targetPosition.angle;
  const mAng = Math.round((sAng + tAng) / 2);

  const runAngle = (ang, ts) => {
    const angles = { [joint]: { joint, angle: ang, confidence: 0.95, isValid: true } };
    if (def.postureRules?.minHipAngle) {
      angles.leftHip = { joint: 'leftHip', angle: 100, confidence: 0.95, isValid: true };
    }
    const analysis = analyzer.analyze(pose, angles, ts);
    return counter.process(analysis, ts);
  };

  runAngle(sAng, 1000);
  runAngle(mAng, 1600);
  runAngle(tAng, 2400);
  runAngle(mAng, 3100);
  const repRes = runAngle(sAng, 3900);
  assert(repRes.rep_count === 1, `${slug} counts 1 full rep (${sAng}° -> ${tAng}° -> ${sAng}°)`);
}

// 2. Unknown exercise handling (NO silent fallback to knee-flexion)
console.log('\n2. Testing unknown/unsupported exercise rejection...');
assert(getExerciseDefinition('unknown-exercise') === null, 'Unknown exercise returns null');
assert(getExerciseDefinition('') === null, 'Empty exercise string returns null');
assert(getExerciseDefinition(null) === null, 'null exercise returns null');
assert(isSupportedExercise('made-up-slug') === false, 'isSupportedExercise rejects unknown slug');

for (const [label, fn] of [
  ['createExerciseAnalyzer', () => createExerciseAnalyzer('unsupported-exercise')],
  ['createRepCounter', () => createRepCounter('unsupported-exercise')],
  ['createMovementQualityAnalyzer', () => createMovementQualityAnalyzer('unsupported-exercise')],
]) {
  let threw = false;
  try {
    fn();
  } catch (err) {
    threw = err.message.includes('Unsupported exercise');
  }
  assert(threw, `${label} throws explicit Unsupported exercise error`);
}

// 3. SessionController: real exercise IDs, nullable metrics, zero-movement guard, multi-set & deduplication
console.log('\n3. Testing SessionController persistence, multi-set, and no-fabricated-metrics guards...');

let loggedPayloads = [];
const mockLogger = async (payload) => {
  loggedPayloads.push(payload);
  return { id: `saved-${loggedPayloads.length}`, ...payload };
};

// Case A: zero movement detected must NOT persist fabricated metrics
const emptyCtrl = new SessionController({
  exerciseId: '65f000000000000000000123',
  exerciseSlug: 'wall-slide-squat',
  exerciseName: 'Wall Slide Squat (45°)',
  targetReps: 10,
  targetSets: 3,
});
emptyCtrl.start(1000);
const emptyRes = await emptyCtrl.complete({ isAuthenticated: true, customLogger: mockLogger });
assert(loggedPayloads.length === 0, 'Zero-movement session does NOT call logger / save fabricated metrics');
assert(emptyRes.no_movement_detected === true, 'Result flags no_movement_detected === true');
assert(emptyRes.movement_score === null, 'No fabricated 88/90 score in empty results');
assert(emptyRes.peak_angle_degrees === null, 'No fabricated 120° peak angle in empty results');

// Case B: multi-set progression with reps tracked, accuracy unavailable -> null persisted (never 90.0), real ID persisted
loggedPayloads = [];
const multiCtrl = new SessionController({
  exerciseId: '65f000000000000000000456',
  exerciseSlug: 'shoulder-abduction-scapular',
  exerciseName: 'Shoulder Abduction (Scapular Plane)',
  assignmentId: '65f000000000000000000789',
  targetReps: 12,
  targetSets: 3,
});
multiCtrl.start(1000);
multiCtrl.updateTelemetry({ repCount: 12, totalRepCount: 12, activeAngle: 94.6 });
assert(multiCtrl.currentSet === 1, 'Starts on Set 1');
const movedToSet2 = multiCtrl.advanceSet(12);
assert(movedToSet2 === true && multiCtrl.currentSet === 2 && multiCtrl.completedSets === 1, 'Advances Set 1 -> Set 2');
multiCtrl.updateTelemetry({ repCount: 12, totalRepCount: 24, activeAngle: 98.2 });
const movedToSet3 = multiCtrl.advanceSet(24);
assert(movedToSet3 === true && multiCtrl.currentSet === 3 && multiCtrl.completedSets === 2, 'Advances Set 2 -> Set 3');
multiCtrl.updateTelemetry({ repCount: 12, totalRepCount: 36, activeAngle: 101.4 });
const finishedLastSet = multiCtrl.advanceSet(36);
assert(finishedLastSet === false && multiCtrl.completedSets === 3, 'Completes all 3 sets');

const savedRes = await multiCtrl.complete({ isAuthenticated: true, customLogger: mockLogger });
assert(loggedPayloads.length === 1, 'Multi-set session logs once on complete');
assert(loggedPayloads[0].exercise_id === '65f000000000000000000456', 'Saves actual exercise_id');
assert(loggedPayloads[0].exercise_slug === 'shoulder-abduction-scapular', 'Saves actual exercise_slug');
assert(loggedPayloads[0].assignment_id === '65f000000000000000000789', 'Saves linked assignment_id');
assert(loggedPayloads[0].sets_completed === 3, 'Saves completed_sets === 3');
assert(loggedPayloads[0].reps_completed === 36, 'Saves cumulative total reps across sets === 36');
assert(loggedPayloads[0].average_form_accuracy_pct === null, 'Unavailable accuracy stored as null (never fabricated 90.0)');
assert(loggedPayloads[0].peak_angle_degrees === 101.4, 'Peak angle tracks highest measured angle');
assert(typeof loggedPayloads[0].client_session_id === 'string' && loggedPayloads[0].client_session_id.length > 5, 'Includes idempotency client_session_id');
assert(savedRes.completed_sets === 3, 'Result includes completed_sets === 3');

// Duplicate completion guard
const dupRes = await multiCtrl.complete({ isAuthenticated: true, customLogger: mockLogger });
assert(loggedPayloads.length === 1 && dupRes === savedRes, 'Duplicate complete() call does not re-submit');

// 4. Source verification of ExerciseListPage, App.jsx, PatientDashboard, ExerciseSessionPage, SessionResultsPage
console.log('\n4. Testing UI modules for removal of hardcoded mocks and silent fallbacks...');
const listSrc = fs.readFileSync(path.resolve(__dirname, '../pages/ExerciseListPage.jsx'), 'utf8');
const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const patientDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PatientDashboard.jsx'), 'utf8');
const sessionPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/ExerciseSessionPage.jsx'), 'utf8');
const resultsPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/SessionResultsPage.jsx'), 'utf8');
const controllerSrc = fs.readFileSync(path.resolve(__dirname, '../services/sessionController.js'), 'utf8');

assert(
  listSrc.includes('buildSessionPayloadFromExercise') &&
    listSrc.includes("'shoulder-abduction-scapular'") &&
    listSrc.includes("'shoulder-external-rotation'") &&
    !listSrc.includes("'seated-knee-extension'") &&
    !listSrc.includes("'wall-slide-squat'"),
  'ExerciseListPage exports buildSessionPayloadFromExercise and active fallback only includes the 2 shoulder exercises'
);
assert(!listSrc.includes("onStart={() => onNavigate('session')}"), 'ExerciseListPage no longer navigates to session without exercise payload');
assert(appSrc.includes('rehab_active_exercise') && appSrc.includes("navigateTo('session', sessionPrescription)"), 'App.jsx preserves selected exercise across navigation and Repeat Session');

assert(!patientDashSrc.includes('Dr. Jenkins'), 'PatientDashboard removed hardcoded Dr. Jenkins placeholder');
assert(!patientDashSrc.includes('5 of 6 days completed'), 'PatientDashboard removed hardcoded 90% adherence placeholder');
assert(patientDashSrc.includes('getMyProgress') && patientDashSrc.includes('getNotifications'), 'PatientDashboard fetches real /progress/me and /notifications');
assert(patientDashSrc.includes('buildPatientDashboardViewModel'), 'PatientDashboard uses buildPatientDashboardViewModel');

assert(sessionPageSrc.includes('resolveSessionConfig'), 'ExerciseSessionPage resolves strict exercise config');
assert(sessionPageSrc.includes('Unsupported Exercise Definition') && sessionPageSrc.includes('No Exercise Selected'), 'ExerciseSessionPage shows explicit error/prompt when missing or unsupported');
assert(!sessionPageSrc.includes("|| 'knee-flexion'"), 'ExerciseSessionPage removed silent knee-flexion fallback');
assert(!sessionPageSrc.includes('const currentSet = 1;'), 'ExerciseSessionPage removed hardcoded single-set const currentSet = 1');
assert(sessionPageSrc.includes('techniqueTips.map'), 'ExerciseSessionPage renders exercise-specific techniqueTips');

assert(!resultsPageSrc.includes('12 / 12') && !resultsPageSrc.includes('movement_score: 88'), 'SessionResultsPage removed hardcoded fake fallback results');
assert(!controllerSrc.includes('seed-knee-ext-001'), 'sessionController.js removed hardcoded seed-knee-ext-001 fallback');

// 5. Phase 9 Integration & Offline Sync Tests
console.log('\n5. Testing Phase 9 final-set tracking, offline sync, and UI integration...');

// Final set auto-counted when completing on Set 3 with active reps (without extra advanceSet)
const finalSetCtrl = createSessionController({
  exerciseId: 'ex-final-set',
  exerciseSlug: 'shoulder-abduction-scapular',
  exerciseName: 'Shoulder Abduction (Scapular Plane)',
  targetReps: 10,
  targetSets: 3,
});
finalSetCtrl.start(0);
finalSetCtrl.updateTelemetry({ repCount: 10, totalRepCount: 10, activeAngle: 92 });
finalSetCtrl.advanceSet(10);
finalSetCtrl.updateTelemetry({ repCount: 10, totalRepCount: 20, activeAngle: 95 });
finalSetCtrl.advanceSet(20);
finalSetCtrl.updateTelemetry({ repCount: 8, totalRepCount: 28, activeAngle: 91 });
let finalSetPayload = null;
const finalSetResult = await finalSetCtrl.complete({
  isAuthenticated: true,
  customLogger: async (p) => {
    finalSetPayload = p;
    return { id: 'sess-final-set-1' };
  },
});
assert(finalSetPayload?.sets_completed === 3, 'Final active set (Set 3 with reps) counts toward sets_completed === 3');
assert(finalSetResult.completed_sets === 3, 'SessionResult reports completed_sets === 3');

// Offline queue and syncOfflineSessions round-trip
globalThis.localStorage.removeItem('offline_sessions');
const offlineCtrl = createSessionController({
  exerciseId: 'ex-offline-01',
  exerciseSlug: 'glute-bridge-pelvic-tilt',
  exerciseName: 'Glute Bridge & Pelvic Tilt',
  targetReps: 10,
  targetSets: 2,
});
offlineCtrl.start(0);
offlineCtrl.updateTelemetry({ repCount: 10, totalRepCount: 10, activeAngle: 168, postureAlert: 'Hip drop' });
const offlineResult = await offlineCtrl.complete({
  isAuthenticated: true,
  customLogger: async () => {
    const err = new Error('Network offline');
    err.isNetworkError = true;
    throw err;
  },
});
assert(offlineResult.is_offline === true && offlineResult.persisted === false, 'Failed save queues session offline cleanly');
const queuedRaw = JSON.parse(globalThis.localStorage.getItem('offline_sessions') || '[]');
assert(queuedRaw.length === 1 && queuedRaw[0].payload?.exercise_slug === 'glute-bridge-pelvic-tilt', 'Offline queue stores structured backend payload');
assert(Array.isArray(queuedRaw[0].payload?.compensation_flags) && queuedRaw[0].payload.compensation_flags.includes('Hip drop'), 'Offline payload preserves compensation_flags');

// Transient 503 keeps item in queue
const transientSync = await syncOfflineSessions({
  isAuthenticated: true,
  customLogger: async () => {
    const err = new Error('DB unavailable');
    err.status = 503;
    throw err;
  },
});
assert(transientSync.syncedCount === 0 && transientSync.remainingCount === 1, 'Transient 503 preserves pending offline session in queue');

// Recovery sync replays payload once and clears queue
const syncedPayloads = [];
const recoveredSync = await syncOfflineSessions({
  isAuthenticated: true,
  customLogger: async (payload) => {
    syncedPayloads.push(payload);
    return { id: 'synced-mongo-1' };
  },
});
assert(recoveredSync.syncedCount === 1 && recoveredSync.remainingCount === 0, 'syncOfflineSessions syncs queued session and clears queue');
assert(syncedPayloads[0]?.client_session_id === offlineCtrl.clientSessionId, 'Synced payload preserves idempotency client_session_id');
assert(globalThis.localStorage.getItem('offline_sessions') === null, 'offline_sessions storage cleared after full sync');

const poseCamSrc = fs.readFileSync(path.resolve(__dirname, '../components/camera/PoseCameraView.jsx'), 'utf8');
const progressPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/ProgressPage.jsx'), 'utf8');
const rxModalSrc = fs.readFileSync(path.resolve(__dirname, '../components/exercise/PrescriptionModal.jsx'), 'utf8');
const reviewSrc = fs.readFileSync(path.resolve(__dirname, '../components/therapist/PatientProgressReview.jsx'), 'utf8');

assert(poseCamSrc.includes('activeAngle: resolvedActiveAngle'), 'PoseCameraView passes fresh resolvedActiveAngle instead of stale React state');
assert(progressPageSrc.includes('Shoulder Abduction (Scapular Plane)') && progressPageSrc.includes('syncOfflineSessions'), 'ProgressPage includes active exercise filters and offline sync');
assert(!progressPageSrc.includes("onNavigate?.('session')"), 'ProgressPage empty-state navigates to exercise library instead of unselected session');
assert(patientDashSrc.includes('syncOfflineSessions') && patientDashSrc.includes('isExerciseActive'), 'PatientDashboard triggers offline sync and guards inactive exercises');
assert(rxModalSrc.includes('shoulder-abduction-scapular') && !rxModalSrc.includes('seated-knee-extension') && !rxModalSrc.includes('value="knee-flexion"'), 'PrescriptionModal uses active shoulder exercise options only');
assert(
  reviewSrc.includes("handleTogglePrescriptionStatus(asgn, 'paused')") &&
    reviewSrc.includes("handleTogglePrescriptionStatus(asgn, 'active')") &&
    reviewSrc.includes("handleTogglePrescriptionStatus(asgn, 'completed')") &&
    reviewSrc.includes('isExerciseActive'),
  'PatientProgressReview supports Pause/Resume/Complete actions and handles inactive exercises safely'
);

console.log(`\n============================================================`);
console.log(`Phase 7 Patient Workflow Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

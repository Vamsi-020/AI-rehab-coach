/**
 * Regression Tests: Authoritative Exercise Activation Consistency Across
 * exerciseDefinitions, ExerciseListPage, PatientDashboard, ExerciseSessionPage,
 * and voiceGuidanceService.
 */

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

import {
  buildSessionPayloadFromExercise,
  isExerciseActive,
  resolveExerciseActivation,
  resolveSessionConfig,
} from '../services/exerciseDefinitions.js';
import {
  createVoiceGuidanceEngine,
  getVoiceCuesForExercise,
} from '../services/voiceGuidanceService.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

console.log('\n--- Running Exercise Activation Consistency Tests ---');

// 1. Baseline defaults preserved when no backend catalog document is passed
assert.strictEqual(isExerciseActive('shoulder-abduction-scapular'), true);
assert.strictEqual(isExerciseActive('shoulder-external-rotation'), true);
assert.strictEqual(isExerciseActive('glute-bridge-pelvic-tilt'), false);

// 2. Backend/Admin override is honored uniformly when catalog status is passed
const adminActivatedGlute = {
  id: 'ex-gb-1',
  slug: 'glute-bridge-pelvic-tilt',
  name: 'Glute Bridge & Pelvic Tilt',
  default_reps: 10,
  default_sets: 3,
  is_active: true,
};
assert.strictEqual(
  resolveExerciseActivation('glute-bridge-pelvic-tilt', adminActivatedGlute).isAvailable,
  true,
  'Authoritative activation honors backend is_active=true for supported exercise'
);

const sessionPayload = buildSessionPayloadFromExercise(adminActivatedGlute);
assert.strictEqual(sessionPayload.is_active, true);
assert.strictEqual(sessionPayload.exercise_is_active, true);

const sessionCfg = resolveSessionConfig(sessionPayload);
assert.strictEqual(sessionCfg.valid, true, 'ExerciseListPage start payload opens session cleanly when active in backend');
assert.strictEqual(sessionCfg.exerciseIsActive, true);
assert.strictEqual(sessionCfg.catalogDoc?.is_active, true);

// Voice guidance honors the same authoritative catalogDoc
const gluteCues = getVoiceCuesForExercise('glute-bridge-pelvic-tilt', 'en', {
  exerciseIsActive: sessionCfg.exerciseIsActive,
  catalogDoc: sessionCfg.catalogDoc,
});
assert(gluteCues && gluteCues.enabled && gluteCues.moving, 'Voice guidance activates for backend-activated supported exercise');

const gluteEngine = createVoiceGuidanceEngine('glute-bridge-pelvic-tilt', {
  exerciseIsActive: sessionCfg.exerciseIsActive,
  catalogDoc: sessionCfg.catalogDoc,
  languageMode: 'en',
  runtime: {},
});
assert(gluteEngine.cues && gluteEngine.englishCues, 'VoiceGuidanceEngine initializes cues when backend catalog marks exercise active');
gluteEngine.setLanguageMode('te');
assert(gluteEngine.cues, 'VoiceGuidanceEngine preserves catalog override across language mode changes');
gluteEngine.dispose();

// 3. Backend deactivation blocks session AND disables voice cues consistently even for shoulder exercises
const adminDeactivatedShoulder = {
  id: 'ex-sa-1',
  slug: 'shoulder-abduction-scapular',
  name: 'Shoulder Abduction (Scapular Plane)',
  is_active: false,
};
assert.strictEqual(
  resolveExerciseActivation('shoulder-abduction-scapular', adminDeactivatedShoulder).isAvailable,
  false
);
const blockedPayload = buildSessionPayloadFromExercise(adminDeactivatedShoulder);
const blockedCfg = resolveSessionConfig(blockedPayload);
assert.strictEqual(blockedCfg.valid, false);
assert.strictEqual(blockedCfg.reason, 'inactive_exercise');
assert.strictEqual(
  getVoiceCuesForExercise('shoulder-abduction-scapular', 'en', {
    exerciseIsActive: false,
    catalogDoc: { is_active: false },
  }),
  null,
  'Voice guidance stays disabled when backend catalog deactivates exercise'
);

// 4. Static wiring verification: pages & session use shared authoritative helpers
const sessionPageSrc = fs.readFileSync(path.join(__dirname, '../pages/ExerciseSessionPage.jsx'), 'utf8');
assert(
  sessionPageSrc.includes('exerciseIsActive') && sessionPageSrc.includes('catalogDoc'),
  'ExerciseSessionPage forwards authoritative activation flags to VoiceGuidanceEngine'
);
const listPageSrc = fs.readFileSync(path.join(__dirname, '../pages/ExerciseListPage.jsx'), 'utf8');
const dashPageSrc = fs.readFileSync(path.join(__dirname, '../pages/PatientDashboard.jsx'), 'utf8');
assert(
  listPageSrc.includes('resolveExerciseActivation') && dashPageSrc.includes('resolveExerciseActivation'),
  'ExerciseListPage and PatientDashboard use shared resolveExerciseActivation'
);

console.log('Exercise Activation Consistency Tests: ALL PASSED\n');

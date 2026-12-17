/**
 * Step 2 — Admin API Client & AdminDashboardPage Integration Checks.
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

console.log('\n--- Running Step 2 Admin Dashboard & Client Tests ---\n');

const clientMod = await import('../api/client.js');

const expectedExports = [
  'getAdminOverview',
  'getAdminActivity',
  'getAdminUsers',
  'createAdminUser',
  'updateAdminUser',
  'getAdminPatients',
  'getAdminTherapists',
  'assignPatientToTherapist',
  'updateAdminPatient',
  'updateAdminTherapist',
  'getAdminSessions',
];

for (const fn of expectedExports) {
  assert(typeof clientMod[fn] === 'function', `client.js exports ${fn}()`);
}

const clientSrc = fs.readFileSync(path.resolve(__dirname, '../api/client.js'), 'utf8');
assert(clientSrc.includes("'/admin/overview'"), 'client.js targets /admin/overview');
assert(clientSrc.includes('/admin/activity'), 'client.js targets /admin/activity');
assert(clientSrc.includes('/admin/users'), 'client.js targets /admin/users');
assert(clientSrc.includes("'/auth/admin/users'"), 'client.js reuses /auth/admin/users');
assert(clientSrc.includes('/admin/patients'), 'client.js targets /admin/patients');
assert(clientSrc.includes('/admin/therapists'), 'client.js targets /admin/therapists');
assert(clientSrc.includes('/assign'), 'client.js targets /admin/patients/{id}/assign');

const adminPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AdminDashboardPage.jsx'), 'utf8');
assert(adminPageSrc.includes('getAdminOverview'), 'AdminDashboardPage uses getAdminOverview');
assert(adminPageSrc.includes('getAdminActivity'), 'AdminDashboardPage uses getAdminActivity');
assert(adminPageSrc.includes('getAdminPatients'), 'AdminDashboardPage uses getAdminPatients');
assert(adminPageSrc.includes('getAdminTherapists'), 'AdminDashboardPage uses getAdminTherapists');
assert(adminPageSrc.includes('getAdminUsers'), 'AdminDashboardPage uses getAdminUsers');
assert(adminPageSrc.includes('updateAdminUser'), 'AdminDashboardPage uses updateAdminUser');
assert(adminPageSrc.includes('createAdminUser'), 'AdminDashboardPage uses createAdminUser');
assert(adminPageSrc.includes('assignPatientToTherapist'), 'AdminDashboardPage uses assignPatientToTherapist');
assert(!adminPageSrc.includes('Step 2 Pending'), 'AdminDashboardPage replaced shell placeholder');
assert(adminPageSrc.includes('Database Unavailable'), 'AdminDashboardPage displays clear DB error state');
assert(adminPageSrc.includes('isAdminRole') && adminPageSrc.includes('isAuthorizedAdmin'), 'AdminDashboardPage enforces component-level admin authorization guard');
assert(adminPageSrc.includes('Administrator Access Required'), 'AdminDashboardPage displays unauthorized message to non-admin users');
assert(adminPageSrc.includes('isTherapistActive'), 'AdminDashboardPage filters active therapists using isTherapistActive');
assert(adminPageSrc.includes('matchedActiveTherapist'), 'openAssignModal matches assigned therapist against active therapists');
assert(adminPageSrc.includes('dashboard refresh failed'), 'handleAssignSubmit separates dashboard refresh failure from assignment save failure');
assert(
  adminPageSrc.includes('getAdminSessions') &&
    adminPageSrc.includes('updateAdminPatient') &&
    adminPageSrc.includes('updateAdminTherapist') &&
    adminPageSrc.includes('Session Monitor') &&
    adminPageSrc.includes('Clinic Operations Coverage') &&
    adminPageSrc.includes('ClinicSettingsPanel') &&
    adminPageSrc.includes('AdminConfirmStatusModal'),
  'AdminDashboardPage supports full Clinic CRM patient/clinician editing, session monitoring, status confirmation, and active Clinic Profile settings'
);

// Runtime behavior checks for assignPatientToTherapist in client.js
const originalFetch = globalThis.fetch;
const originalLocalStorage = globalThis.localStorage;
try {
  globalThis.localStorage = {
    getItem: (k) => (k === 'rehab_token' ? 'mock-admin-jwt' : null),
  };

  let capturedUrl = '';
  let capturedOpts = null;
  globalThis.fetch = async (url, opts) => {
    capturedUrl = url;
    capturedOpts = opts;
    return {
      ok: true,
      status: 200,
      json: async () => ({
        user_id: 'pat-1',
        full_name: 'Ram',
        assigned_therapist_id: 'pt-1',
        assigned_therapist_name: 'Dr. Sarah Jenkins',
      }),
    };
  };

  const assignRes = await clientMod.assignPatientToTherapist('pat-1', {
    therapist_user_id: 'pt-1',
    injury_condition: 'ACL Rehab',
  });
  assert(capturedUrl.endsWith('/admin/patients/pat-1/assign'), 'assignPatientToTherapist calls PATCH /admin/patients/{id}/assign');
  assert(capturedOpts?.method === 'PATCH', 'assignPatientToTherapist uses PATCH method');
  assert(capturedOpts?.headers?.Authorization === 'Bearer mock-admin-jwt', 'assignPatientToTherapist attaches Bearer token');
  assert(assignRes.assigned_therapist_name === 'Dr. Sarah Jenkins', 'assignPatientToTherapist returns updated assignment payload');

  // Verify descriptive network error instead of raw TypeError: Failed to fetch
  globalThis.fetch = async () => {
    throw new TypeError('Failed to fetch');
  };
  let caughtNetErr = null;
  try {
    await clientMod.assignPatientToTherapist('pat-1', { therapist_user_id: 'pt-1' });
  } catch (err) {
    caughtNetErr = err;
  }
  assert(caughtNetErr !== null, 'assignPatientToTherapist throws on network error');
  assert(caughtNetErr?.isNetworkError === true, 'Network failure marks error.isNetworkError = true');
  assert(
    caughtNetErr?.message.includes('Unable to reach the backend server'),
    'Network failure exposes descriptive diagnostic error instead of generic Failed to fetch'
  );
} finally {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
}

import { resolveSessionConfig } from '../services/exerciseDefinitions.js';

// Phase 19 Admin Exercise Management & Catalogue Integration Tests
const exercisePanelSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/admin/AdminExercisePanel.jsx'),
  'utf8'
);
const exerciseListSrc = fs.readFileSync(
  path.resolve(__dirname, '../pages/ExerciseListPage.jsx'),
  'utf8'
);
const rxModalSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/exercise/PrescriptionModal.jsx'),
  'utf8'
);

assert(
  adminPageSrc.includes('AdminExercisePanel') &&
    adminPageSrc.includes('getAdminExercises') &&
    adminPageSrc.includes('Exercise Management'),
  'AdminDashboardPage integrates AdminExercisePanel and getAdminExercises'
);
assert(
  exercisePanelSrc.includes('createAdminExercise') &&
    exercisePanelSrc.includes('updateAdminExercise') &&
    exercisePanelSrc.includes('updateAdminExerciseStatus') &&
    exercisePanelSrc.includes('Requires AI Configuration') &&
    exercisePanelSrc.includes('Confirm Deactivate') &&
    exercisePanelSrc.includes('Confirm Activate') &&
    exercisePanelSrc.includes('disabled={formMode === \'edit\'}'),
  'AdminExercisePanel supports Add, Edit (preserving slug), Activate/Deactivate confirmation, and honest AI readiness status'
);
assert(
  exerciseListSrc.includes('ai_configured') && rxModalSrc.includes("typeof ex.is_active === 'boolean'"),
  'ExerciseListPage and PrescriptionModal respect dynamic backend is_active & ai_configured flags'
);

const reactivatedConfig = resolveSessionConfig({
  exercise_id: 'seated-knee-extension',
  exercise_slug: 'seated-knee-extension',
  exercise_is_active: true,
});
assert(
  reactivatedConfig.valid === true && reactivatedConfig.exerciseSlug === 'seated-knee-extension',
  'resolveSessionConfig dynamically honors Admin reactivation (exercise_is_active: true) for registered pose exercises'
);
const deactivatedShoulderConfig = resolveSessionConfig({
  exercise_id: 'shoulder-abduction-scapular',
  exercise_slug: 'shoulder-abduction-scapular',
  exercise_is_active: false,
});
assert(
  deactivatedShoulderConfig.valid === false && deactivatedShoulderConfig.reason === 'inactive_exercise',
  'resolveSessionConfig dynamically blocks Admin-deactivated shoulder exercise'
);

// Runtime fetch checks for Admin Exercise API client helpers
try {
  globalThis.localStorage = {
    getItem: (k) => (k === 'rehab_token' ? 'mock-admin-jwt' : null),
  };
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null });
    return {
      ok: true,
      status: 200,
      json: async () => ({ exercises: [], total: 0, id: 'ex-1', is_active: false }),
    };
  };

  await clientMod.getAdminExercises();
  await clientMod.createAdminExercise({ name: 'Scapular Slide', slug: 'scapular-slide', category: 'Shoulder', description: 'Wall slide drill.', target_joint: 'shoulder' });
  await clientMod.updateAdminExercise('ex-1', { description: 'Updated drill' });
  await clientMod.updateAdminExerciseStatus('ex-1', false);

  assert(calls[0].url.endsWith('/admin/exercises') && calls[0].method === 'GET', 'getAdminExercises calls GET /admin/exercises');
  assert(calls[1].url.endsWith('/admin/exercises') && calls[1].method === 'POST', 'createAdminExercise calls POST /admin/exercises');
  assert(calls[2].url.endsWith('/admin/exercises/ex-1') && calls[2].method === 'PATCH', 'updateAdminExercise calls PATCH /admin/exercises/{id}');
  assert(
    calls[3].url.endsWith('/admin/exercises/ex-1/status') &&
      calls[3].method === 'PATCH' &&
      calls[3].body?.is_active === false,
    'updateAdminExerciseStatus calls PATCH /admin/exercises/{id}/status'
  );
} finally {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
}

console.log(`\n============================================================`);
console.log(`Step 2 Admin Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

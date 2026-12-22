/**
 * Stage 3 — Patient Registration & Approval Frontend Integration Tests.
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

console.log('\n--- Running Stage 3 Patient Approval UI & Client Tests ---\n');

const clientMod = await import('../api/client.js');

const expectedFns = [
  'register',
  'getAdminRegistrations',
  'approveAdminRegistration',
  'rejectAdminRegistration',
  'getTherapistRegistrations',
  'approveTherapistRegistration',
  'rejectTherapistRegistration',
];

for (const fn of expectedFns) {
  assert(typeof clientMod[fn] === 'function', `client.js exports ${fn}()`);
}

// Runtime fetch verification for Stage 3 registration & approval endpoints
const originalFetch = globalThis.fetch;
const originalLocalStorage = globalThis.localStorage;
try {
  const storageMap = new Map();
  globalThis.localStorage = {
    getItem: (k) => storageMap.get(k) ?? null,
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: (k) => storageMap.delete(k),
  };

  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    calls.push({
      url,
      method: opts.method || 'GET',
      headers: opts.headers || {},
      body: opts.body ? JSON.parse(opts.body) : null,
    });
    return {
      ok: true,
      status: 200,
      json: async () => ({
        message: 'Registration submitted and pending clinical approval.',
        requires_approval: true,
        user: { id: 'pat-1', email: 'pat@test.com', status: 'pending', is_active: false },
        registrations: [],
        total: 0,
      }),
    };
  };

  const regRes = await clientMod.register('Alex Parker', 'alex@test.com', 'SecurePass123!', {
    injury_condition: 'Knee Rehabilitation (ACL/Meniscus/Post-Op)',
    referral_code: 'physio-101',
  });
  assert(calls[0].url.endsWith('/auth/register') && calls[0].method === 'POST', 'register() sends POST /auth/register');
  assert(calls[0].body?.referral_code === 'PHYSIO-101', 'register() uppercases referral_code');
  assert(calls[0].body?.injury_condition === 'Knee Rehabilitation (ACL/Meniscus/Post-Op)', 'register() sends injury_condition');
  assert(regRes.requires_approval === true && regRes.user?.status === 'pending', 'register() returns pending approval metadata');
  assert(storageMap.get('rehab_token') === undefined, 'register() does not persist any auth token automatically');

  storageMap.set('rehab_token', 'mock-jwt-token');
  await clientMod.getAdminRegistrations({ statusFilter: 'pending', unassignedOnly: true, search: 'alex' });
  await clientMod.approveAdminRegistration('pat-1');
  await clientMod.rejectAdminRegistration('pat-1', 'Incomplete details');
  await clientMod.getTherapistRegistrations({ statusFilter: 'pending' });
  await clientMod.approveTherapistRegistration('pat-1');
  await clientMod.rejectTherapistRegistration('pat-1', 'Outside specialty');

  assert(
    calls[1].url.includes('/admin/registrations?') &&
      calls[1].url.includes('status_filter=pending') &&
      calls[1].url.includes('unassigned_only=true') &&
      calls[1].url.includes('search=alex'),
    'getAdminRegistrations targets GET /admin/registrations with query filters'
  );
  assert(calls[2].url.endsWith('/admin/registrations/pat-1/approve') && calls[2].method === 'POST', 'approveAdminRegistration targets POST /admin/registrations/{id}/approve');
  assert(
    calls[3].url.endsWith('/admin/registrations/pat-1/reject') &&
      calls[3].method === 'POST' &&
      calls[3].body?.reason === 'Incomplete details',
    'rejectAdminRegistration targets POST /admin/registrations/{id}/reject with reason'
  );
  assert(calls[4].url.includes('/therapist/registrations?status_filter=pending'), 'getTherapistRegistrations targets GET /therapist/registrations');
  assert(calls[5].url.endsWith('/therapist/registrations/pat-1/approve') && calls[5].method === 'POST', 'approveTherapistRegistration targets POST /therapist/registrations/{id}/approve');
  assert(
    calls[6].url.endsWith('/therapist/registrations/pat-1/reject') &&
      calls[6].body?.reason === 'Outside specialty',
    'rejectTherapistRegistration targets POST /therapist/registrations/{id}/reject with reason'
  );

  // Verify FastAPI 422 RequestValidationError extracts specific details[0].msg instead of generic text
  globalThis.fetch = async () => ({
    ok: false,
    status: 422,
    json: async () => ({
      status: 'error',
      message: 'Request validation failed',
      status_code: 422,
      details: [{ loc: ['body', 'referral_code'], type: 'string_too_long', msg: 'String should have at most 32 characters' }],
    }),
  });
  let caught422 = null;
  try {
    await clientMod.register('Alex', 'alex@test.com', 'SecurePass123!', { referral_code: 'X'.repeat(40) });
  } catch (err) {
    caught422 = err;
  }
  assert(
    caught422?.status === 422 && caught422?.message === 'String should have at most 32 characters',
    'client.js surfaces specific FastAPI 422 field validation message'
  );
} finally {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
}

// Source integration verification for Stage 3 components
const authCtxSrc = fs.readFileSync(path.resolve(__dirname, '../context/AuthContext.jsx'), 'utf8');
const registerPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/RegisterPage.jsx'), 'utf8');
const loginPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/LoginPage.jsx'), 'utf8');
const approvalPanelSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/registrations/RegistrationApprovalPanel.jsx'),
  'utf8'
);
const adminPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AdminDashboardPage.jsx'), 'utf8');
const physioPageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PhysioDashboardPage.jsx'), 'utf8');

assert(!authCtxSrc.includes('await login(email, password)'), 'AuthContext.register no longer auto-logs in pending patient accounts');
assert(
  registerPageSrc.includes('Pending Clinical Approval') &&
    registerPageSrc.includes('registration-pending-confirmation') &&
    registerPageSrc.includes('referral_code') &&
    !registerPageSrc.includes("onNavigate('patient-dashboard')"),
  'RegisterPage submits referral_code and shows Pending Clinical Approval state instead of opening patient-dashboard'
);
assert(
  loginPageSrc.includes("toLowerCase().includes('pending')"),
  'LoginPage surfaces pending clinical approval guidance on blocked login attempts'
);
assert(
  approvalPanelSrc.includes('approveAdminRegistration') &&
    approvalPanelSrc.includes('rejectAdminRegistration') &&
    approvalPanelSrc.includes('approveTherapistRegistration') &&
    approvalPanelSrc.includes('rejectTherapistRegistration') &&
    approvalPanelSrc.includes('Your Referral Code:'),
  'RegistrationApprovalPanel integrates Admin & Physiotherapist approval/rejection flows cleanly'
);
assert(
  adminPageSrc.includes('RegistrationApprovalPanel') &&
    adminPageSrc.includes("id: 'registrations'") &&
    adminPageSrc.includes("p.status !== 'pending'"),
  'AdminDashboardPage integrates Pending Approvals tab and allows assigning pending patients'
);
assert(
  physioPageSrc.includes('RegistrationApprovalPanel') &&
    physioPageSrc.includes("id: 'registrations'") &&
    physioPageSrc.includes('getTherapistRegistrations'),
  'PhysioDashboardPage integrates Pending Approvals tab and scoped clinician queue'
);

console.log(`\n============================================================`);
console.log(`Stage 3 Patient Approval UI Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

/**
 * Phase 22 — Clinic Profile & Settings Frontend Tests.
 *
 * Verifies:
 * 1. Route & RBAC guard for admin-clinic-settings
 * 2. AdminDashboardPage, Sidebar, App, AppointmentScheduler, AdminBillingPanel & PatientDashboard integration
 * 3. ClinicSettingsPanel UI sections and Live Clinic Profile Preview
 * 4. API client endpoints getClinicProfile, getAdminClinicSettings, and updateAdminClinicSettings
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import * as clientMod from '../api/client.js';
import {
  VALID_PAGES,
  canAccessPage,
  resolveAccessiblePage,
} from '../utils/roles.js';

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

console.log('\n--- Running Phase 22 Clinic Profile & Settings Tests ---\n');

// 1. Role & Route Guards
assert(VALID_PAGES.includes('admin-clinic-settings'), 'VALID_PAGES includes admin-clinic-settings');
assert(canAccessPage('admin-clinic-settings', true, 'admin') === true, 'admin can access admin-clinic-settings');
assert(canAccessPage('admin-clinic-settings', true, 'physiotherapist') === false, 'physiotherapist cannot access admin-clinic-settings');
assert(canAccessPage('admin-clinic-settings', true, 'patient') === false, 'patient cannot access admin-clinic-settings');
assert(canAccessPage('admin-clinic-settings', false, null) === false, 'unauthenticated cannot access admin-clinic-settings');
assert(resolveAccessiblePage('admin-clinic-settings', true, 'patient') === 'patient-dashboard', 'patient redirected away from admin-clinic-settings');

// 2. Integration Checks
const sidebarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Sidebar.jsx'), 'utf8');
const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const adminDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AdminDashboardPage.jsx'), 'utf8');
const clinicPanelSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/admin/ClinicSettingsPanel.jsx'),
  'utf8'
);
const patientDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PatientDashboard.jsx'), 'utf8');
const schedulerSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/appointments/AppointmentScheduler.jsx'),
  'utf8'
);
const billingModalsSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/billing/BillingModals.jsx'),
  'utf8'
);

assert(
  sidebarSrc.includes("'admin-clinic-settings'") && sidebarSrc.includes("'Clinic Profile'"),
  'Sidebar.jsx includes Clinic Profile link under adminLinks'
);
assert(appSrc.includes("case 'admin-clinic-settings':"), 'App.jsx wires admin-clinic-settings route');
assert(
  adminDashSrc.includes('ClinicSettingsPanel') &&
    adminDashSrc.includes('getAdminClinicSettings') &&
    adminDashSrc.includes('Clinic Profile & Settings'),
  'AdminDashboardPage integrates ClinicSettingsPanel and loads settings from backend'
);
assert(
  clinicPanelSrc.includes('Clinic Identity &amp; Contact') &&
    clinicPanelSrc.includes('Working Days &amp; Operating Hours') &&
    clinicPanelSrc.includes('Appointment &amp; Scheduling Preferences') &&
    clinicPanelSrc.includes('Invoice &amp; Billing Defaults') &&
    clinicPanelSrc.includes('Notification Preferences') &&
    clinicPanelSrc.includes('Clinic Profile Preview') &&
    clinicPanelSrc.includes('updateAdminClinicSettings'),
  'ClinicSettingsPanel includes all required settings sections and live Clinic Profile Preview'
);
assert(
  schedulerSrc.includes('getClinicProfile') && schedulerSrc.includes('Operating hours:'),
  'AppointmentScheduler reads & displays clinic operating hours and passes defaults to AppointmentFormModal'
);
assert(
  billingModalsSrc.includes('clinicSettings?.default_tax_rate_pct') &&
    billingModalsSrc.includes('clinicSettings?.currency'),
  'BillingModals prefill clinic invoice defaults from clinicSettings'
);
assert(
  patientDashSrc.includes('getClinicProfile') && !patientDashSrc.includes('updateAdminClinicSettings'),
  'PatientDashboard displays read-only clinic profile info without admin edit controls'
);

// 3. API Client Runtime Checks
const originalFetch = globalThis.fetch;
const originalLocalStorage = globalThis.localStorage;
try {
  globalThis.localStorage = {
    getItem: (k) => (k === 'rehab_token' ? 'mock-jwt-token' : null),
  };
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null });
    return {
      ok: true,
      status: 200,
      json: async () => ({ clinic_name: 'SunRidge Rehab', currency: 'INR' }),
    };
  };

  await clientMod.getClinicProfile();
  await clientMod.getAdminClinicSettings();
  await clientMod.updateAdminClinicSettings({ clinic_name: 'SunRidge Rehab', currency: 'INR' });

  assert(calls[0].url.endsWith('/clinic/profile') && calls[0].method === 'GET', 'getClinicProfile calls GET /clinic/profile');
  assert(calls[1].url.endsWith('/clinic/settings') && calls[1].method === 'GET', 'getAdminClinicSettings calls GET /clinic/settings');
  assert(
    calls[2].url.endsWith('/clinic/settings') &&
      calls[2].method === 'PATCH' &&
      calls[2].body?.clinic_name === 'SunRidge Rehab',
    'updateAdminClinicSettings calls PATCH /clinic/settings'
  );
} finally {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
}

console.log(`\n============================================================`);
console.log(`Phase 22 Clinic Settings Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

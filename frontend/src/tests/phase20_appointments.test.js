/**
 * Phase 20 — Clinic Appointment Management System Frontend Tests.
 *
 * Verifies:
 * 1. Route & role isolation for admin-appointments and physio-appointments
 * 2. Sidebar & App integration across Admin, Physiotherapist, and Patient portals
 * 3. API client endpoints for appointments CRUD, rescheduling, cancellation, status, stats, and /my
 * 4. AppointmentScheduler & AppointmentModals calendar views, filters, conflict handling, and read-only patient UI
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

console.log('\n--- Running Phase 20 Appointment Management Tests ---\n');

// 1. Role & route isolation
assert(
  VALID_PAGES.includes('admin-appointments') && VALID_PAGES.includes('physio-appointments'),
  'VALID_PAGES includes admin-appointments and physio-appointments'
);
assert(canAccessPage('admin-appointments', true, 'admin') === true, 'admin can access admin-appointments');
assert(canAccessPage('admin-appointments', true, 'physiotherapist') === false, 'physiotherapist cannot access admin-appointments');
assert(canAccessPage('admin-appointments', true, 'patient') === false, 'patient cannot access admin-appointments');
assert(canAccessPage('admin-appointments', false, null) === false, 'unauthenticated cannot access admin-appointments');

assert(canAccessPage('physio-appointments', true, 'physiotherapist') === true, 'physiotherapist can access physio-appointments');
assert(canAccessPage('physio-appointments', true, 'therapist') === true, 'therapist can access physio-appointments');
assert(canAccessPage('physio-appointments', true, 'admin') === false, 'admin cannot access physio-appointments directly');
assert(canAccessPage('physio-appointments', true, 'patient') === false, 'patient cannot access physio-appointments');
assert(resolveAccessiblePage('physio-appointments', true, 'patient') === 'patient-dashboard', 'patient redirected from physio-appointments to patient-dashboard');

// 2. Source & integration checks across Admin, Physio, Patient, Sidebar, App
const sidebarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Sidebar.jsx'), 'utf8');
const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const adminDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AdminDashboardPage.jsx'), 'utf8');
const physioDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PhysioDashboardPage.jsx'), 'utf8');
const patientDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PatientDashboard.jsx'), 'utf8');
const schedulerSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/appointments/AppointmentScheduler.jsx'),
  'utf8'
);
const modalsSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/appointments/AppointmentModals.jsx'),
  'utf8'
);

assert(
  sidebarSrc.includes("'admin-appointments'") && sidebarSrc.includes("'physio-appointments'"),
  'Sidebar.jsx adds Appointments link for both Admin and Physiotherapist roles'
);
assert(
  appSrc.includes("case 'admin-appointments':") && appSrc.includes("case 'physio-appointments':"),
  'App.jsx wires admin-appointments and physio-appointments routes'
);
assert(
  adminDashSrc.includes('AppointmentScheduler') && adminDashSrc.includes("roleMode=\"admin\""),
  'AdminDashboardPage integrates AppointmentScheduler in admin mode'
);
assert(
  physioDashSrc.includes('AppointmentScheduler') && physioDashSrc.includes("roleMode=\"physio\""),
  'PhysioDashboardPage integrates AppointmentScheduler in physio mode'
);
assert(
  patientDashSrc.includes('getMyAppointments') &&
    patientDashSrc.includes('My Clinic Appointments') &&
    !patientDashSrc.includes('createAppointment') &&
    !patientDashSrc.includes('cancelAppointment'),
  'PatientDashboard renders read-only upcoming & history appointments without create/cancel controls'
);
assert(
  schedulerSrc.includes('Daily View') &&
    schedulerSrc.includes('Weekly View') &&
    schedulerSrc.includes('Monthly View') &&
    schedulerSrc.includes('List View') &&
    schedulerSrc.includes("Today's Appointments") &&
    schedulerSrc.includes('Upcoming Appointments') &&
    schedulerSrc.includes('Completed Appointments') &&
    schedulerSrc.includes('Cancelled Appointments'),
  'AppointmentScheduler provides Daily, Weekly, Monthly, List views and status summary metrics'
);
assert(
  modalsSrc.includes('AppointmentFormModal') &&
    modalsSrc.includes('AppointmentCancelModal') &&
    modalsSrc.includes('createAppointment') &&
    modalsSrc.includes('rescheduleAppointment') &&
    modalsSrc.includes('cancelAppointment') &&
    modalsSrc.includes('timezone_offset_minutes'),
  'AppointmentModals handle create/edit/reschedule/cancel and local timezone offsets'
);

// 3. Runtime fetch behavior checks for Appointment API client helpers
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
      json: async () => ({ appointments: [], upcoming: [], past: [], id: 'appt-1', status: 'scheduled' }),
    };
  };

  await clientMod.getAppointments({ statusFilter: 'confirmed', search: 'alice' });
  await clientMod.getMyAppointments();
  await clientMod.getAppointmentStats();
  await clientMod.createAppointment({
    patient_id: 'pat-1',
    appointment_date: '2026-12-30',
    start_time: '10:00',
    duration_minutes: 30,
    reason: 'Shoulder review',
  });
  await clientMod.rescheduleAppointment('appt-1', {
    appointment_date: '2026-12-31',
    start_time: '11:00',
    duration_minutes: 45,
  });
  await clientMod.cancelAppointment('appt-1', 'Unavailable');
  await clientMod.updateAppointmentStatus('appt-1', { status: 'completed' });

  assert(
    calls[0].url.includes('/appointments?') &&
      calls[0].url.includes('status_filter=confirmed') &&
      calls[0].url.includes('search=alice'),
    'getAppointments serializes search & status_filter query params'
  );
  assert(calls[1].url.endsWith('/appointments/my') && calls[1].method === 'GET', 'getMyAppointments calls GET /appointments/my');
  assert(calls[2].url.endsWith('/appointments/stats') && calls[2].method === 'GET', 'getAppointmentStats calls GET /appointments/stats');
  assert(calls[3].url.endsWith('/appointments') && calls[3].method === 'POST', 'createAppointment calls POST /appointments');
  assert(
    calls[4].url.endsWith('/appointments/appt-1/reschedule') && calls[4].method === 'PATCH',
    'rescheduleAppointment calls PATCH /appointments/{id}/reschedule'
  );
  assert(
    calls[5].url.endsWith('/appointments/appt-1/cancel') &&
      calls[5].method === 'PATCH' &&
      calls[5].body?.cancellation_reason === 'Unavailable',
    'cancelAppointment calls PATCH /appointments/{id}/cancel with reason'
  );
  assert(
    calls[6].url.endsWith('/appointments/appt-1/status') &&
      calls[6].method === 'PATCH' &&
      calls[6].body?.status === 'completed',
    'updateAppointmentStatus calls PATCH /appointments/{id}/status'
  );
} finally {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
}

console.log(`\n============================================================`);
console.log(`Phase 20 Appointment Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

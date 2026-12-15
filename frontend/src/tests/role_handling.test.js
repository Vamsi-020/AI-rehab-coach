/**
 * Step 1 — Three-Role Routing, Access Protection & Navigation Tests.
 *
 * Verifies:
 * - admin -> admin-dashboard
 * - physiotherapist / therapist -> physio-dashboard
 * - patient -> patient-dashboard
 * - Unauthenticated users are redirected to login for protected routes
 * - Users cannot access dashboards belonging to other roles
 * - App.jsx, Navbar.jsx, Sidebar.jsx, LoginPage.jsx, and AuthContext.jsx alignment
 * - .demo-quickbar is gated by import.meta.env.DEV
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  ADMIN_ROLES,
  PHYSIO_ROLES,
  CLINICIAN_ROLES,
  PATIENT_ROLES,
  VALID_PAGES,
  normalizeRole,
  isAdminRole,
  isPhysioRole,
  isPatientRole,
  isClinicianRole,
  getDefaultDashboardPage,
  getRoleDisplayLabel,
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

console.log('\n--- Running Step 1 Three-Role Routing & Access Control Tests ---\n');

// 1. Role sets & normalization
assert(ADMIN_ROLES.includes('admin'), 'ADMIN_ROLES includes admin');
assert(PHYSIO_ROLES.includes('physiotherapist') && PHYSIO_ROLES.includes('therapist'), 'PHYSIO_ROLES includes physiotherapist and therapist');
assert(PATIENT_ROLES.includes('patient'), 'PATIENT_ROLES includes patient');
assert(CLINICIAN_ROLES.includes('physiotherapist') && CLINICIAN_ROLES.includes('therapist') && CLINICIAN_ROLES.includes('admin'), 'CLINICIAN_ROLES preserved');
assert(VALID_PAGES.includes('admin-dashboard'), 'VALID_PAGES includes admin-dashboard');
assert(normalizeRole(' Physiotherapist ') === 'physiotherapist', 'normalizeRole trims and lowercases');

// 2. Role predicates & post-login default dashboards
assert(isAdminRole('admin') && isAdminRole(' ADMIN '), 'isAdminRole matches admin');
assert(!isAdminRole('physiotherapist') && !isAdminRole('patient'), 'isAdminRole rejects non-admin');
assert(getDefaultDashboardPage('admin') === 'admin-dashboard', 'admin -> admin-dashboard');
assert(getDefaultDashboardPage('ADMIN') === 'admin-dashboard', 'ADMIN -> admin-dashboard');

for (const role of ['physiotherapist', 'therapist', ' Physiotherapist ', 'THERAPIST']) {
  assert(isPhysioRole(role) === true, `isPhysioRole('${role}') === true`);
  assert(isClinicianRole(role) === true, `isClinicianRole('${role}') === true`);
  assert(getDefaultDashboardPage(role) === 'physio-dashboard', `getDefaultDashboardPage('${role}') === 'physio-dashboard'`);
}

for (const role of ['patient', 'PATIENT', '', null, undefined, 'physio']) {
  assert(isPhysioRole(role) === false, `isPhysioRole(${JSON.stringify(role)}) === false`);
  assert(getDefaultDashboardPage(role) === 'patient-dashboard', `getDefaultDashboardPage(${JSON.stringify(role)}) === 'patient-dashboard'`);
}
assert(isPatientRole('patient') && isPatientRole(' PATIENT '), 'isPatientRole matches patient');

assert(getRoleDisplayLabel('physiotherapist') === 'Physiotherapist', 'Display label for physiotherapist');
assert(getRoleDisplayLabel('therapist') === 'Therapist', 'Display label for therapist');
assert(getRoleDisplayLabel('admin') === 'Administrator', 'Display label for admin');
assert(getRoleDisplayLabel('patient') === 'Rehabilitation Patient', 'Display label for patient');

// 3. Unauthenticated access protection
const protectedPages = [
  'admin-dashboard',
  'physio-dashboard',
  'patient-dashboard',
  'session',
  'session-results',
  'progress',
];
for (const page of protectedPages) {
  assert(canAccessPage(page, false, null) === false, `Unauthenticated cannot access ${page}`);
  assert(resolveAccessiblePage(page, false, null) === 'login', `Unauthenticated ${page} -> login`);
  assert(resolveAccessiblePage(page, true, null) === 'login', `Auth without role on ${page} -> login`);
}

for (const pub of ['landing', 'login', 'register', 'exercises']) {
  assert(canAccessPage(pub, false, null) === true, `Unauthenticated can access public page ${pub}`);
  assert(resolveAccessiblePage(pub, false, null) === pub, `Unauthenticated stays on ${pub}`);
}

// 4. Cross-role dashboard isolation
// Admin
assert(canAccessPage('admin-dashboard', true, 'admin') === true, 'admin can access admin-dashboard');
assert(canAccessPage('physio-dashboard', true, 'admin') === false, 'admin cannot access physio-dashboard');
assert(canAccessPage('patient-dashboard', true, 'admin') === false, 'admin cannot access patient-dashboard');
assert(resolveAccessiblePage('physio-dashboard', true, 'admin') === 'admin-dashboard', 'admin on physio-dashboard -> admin-dashboard');
assert(resolveAccessiblePage('patient-dashboard', true, 'admin') === 'admin-dashboard', 'admin on patient-dashboard -> admin-dashboard');
assert(resolveAccessiblePage('login', true, 'admin') === 'admin-dashboard', 'authenticated admin on login -> admin-dashboard');

// Physiotherapist & Therapist
for (const role of ['physiotherapist', 'therapist']) {
  assert(canAccessPage('physio-dashboard', true, role) === true, `${role} can access physio-dashboard`);
  assert(canAccessPage('admin-dashboard', true, role) === false, `${role} cannot access admin-dashboard`);
  assert(canAccessPage('patient-dashboard', true, role) === false, `${role} cannot access patient-dashboard`);
  assert(resolveAccessiblePage('admin-dashboard', true, role) === 'physio-dashboard', `${role} on admin-dashboard -> physio-dashboard`);
  assert(resolveAccessiblePage('patient-dashboard', true, role) === 'physio-dashboard', `${role} on patient-dashboard -> physio-dashboard`);
  assert(resolveAccessiblePage('login', true, role) === 'physio-dashboard', `authenticated ${role} on login -> physio-dashboard`);
}

// Patient
assert(canAccessPage('patient-dashboard', true, 'patient') === true, 'patient can access patient-dashboard');
assert(canAccessPage('session', true, 'patient') === true, 'patient can access session');
assert(canAccessPage('progress', true, 'patient') === true, 'patient can access progress');
assert(canAccessPage('admin-dashboard', true, 'patient') === false, 'patient cannot access admin-dashboard');
assert(canAccessPage('physio-dashboard', true, 'patient') === false, 'patient cannot access physio-dashboard');
assert(resolveAccessiblePage('admin-dashboard', true, 'patient') === 'patient-dashboard', 'patient on admin-dashboard -> patient-dashboard');
assert(resolveAccessiblePage('physio-dashboard', true, 'patient') === 'patient-dashboard', 'patient on physio-dashboard -> patient-dashboard');
assert(resolveAccessiblePage('login', true, 'patient') === 'patient-dashboard', 'authenticated patient on login -> patient-dashboard');

// Unknown page fallback
assert(resolveAccessiblePage('nonexistent-page', false, null) === 'landing', 'unknown page falls back to landing');

// 5. Structural verification of App.jsx, Navbar.jsx, Sidebar.jsx, LoginPage.jsx, AuthContext.jsx
const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const loginSrc = fs.readFileSync(path.resolve(__dirname, '../pages/LoginPage.jsx'), 'utf8');
const navbarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Navbar.jsx'), 'utf8');
const sidebarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Sidebar.jsx'), 'utf8');
const authCtxSrc = fs.readFileSync(path.resolve(__dirname, '../context/AuthContext.jsx'), 'utf8');

assert(appSrc.includes('resolveAccessiblePage'), 'App.jsx enforces resolveAccessiblePage route guard');
assert(appSrc.includes("case 'admin-dashboard':"), 'App.jsx renders admin-dashboard route');
assert(appSrc.includes('import.meta.env.DEV &&'), 'App.jsx gates .demo-quickbar behind import.meta.env.DEV');

assert(loginSrc.includes('getDefaultDashboardPage'), 'LoginPage.jsx routes via getDefaultDashboardPage');
assert(!loginSrc.includes("role === 'physio'"), 'LoginPage.jsx does not use mismatched physio role string');

assert(navbarSrc.includes('getDefaultDashboardPage'), 'Navbar.jsx uses getDefaultDashboardPage');
assert(navbarSrc.includes('isAdminRole') && navbarSrc.includes('isPhysioRole') && navbarSrc.includes('isPatientRole'), 'Navbar.jsx separates admin, physio, and patient nav links');
assert(navbarSrc.includes('admin-dashboard'), 'Navbar.jsx includes admin-dashboard link for admin role');
assert(!navbarSrc.includes("user?.role === 'physio'"), 'Navbar.jsx removed broken user?.role === physio check');

assert(sidebarSrc.includes('adminLinks') && sidebarSrc.includes('physioLinks') && sidebarSrc.includes('patientLinks'), 'Sidebar.jsx defines adminLinks, physioLinks, and patientLinks');
assert(sidebarSrc.includes('isAdminRole') && sidebarSrc.includes('isPhysioRole') && sidebarSrc.includes('isPatientRole'), 'Sidebar.jsx selects links by user role');
assert(!sidebarSrc.includes('Switch to'), 'Sidebar.jsx removed unauthorized cross-role view switcher');
assert(!sidebarSrc.includes("user?.role === 'physio'"), 'Sidebar.jsx removed broken user?.role === physio check');

assert(authCtxSrc.includes("const TOKEN_KEY = 'rehab_token'") && authCtxSrc.includes("const USER_KEY = 'rehab_user'"), 'AuthContext.jsx preserves token storage keys');
assert(authCtxSrc.includes('const login =') && authCtxSrc.includes('const logout ='), 'AuthContext.jsx preserves login and logout');

console.log(`\n============================================================`);
console.log(`Step 1 Role & Routing Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

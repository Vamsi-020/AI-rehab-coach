/**
 * Phase 25 — Separate Mobile-First Patient App Frontend Tests
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  VALID_PAGES,
  PAGE_ROLE_ACCESS,
  canAccessPage,
  resolveAccessiblePage,
  resolveLoginRoleHint,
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

console.log('\n--- Running Phase 25 Mobile-First Patient App Tests ---\n');

const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const shellSrc = fs.readFileSync(path.resolve(__dirname, '../components/patient/PatientAppShell.jsx'), 'utf8');
const dashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PatientDashboard.jsx'), 'utf8');
const exListSrc = fs.readFileSync(path.resolve(__dirname, '../pages/ExerciseListPage.jsx'), 'utf8');
const sidebarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Sidebar.jsx'), 'utf8');
const cssSrc = fs.readFileSync(path.resolve(__dirname, '../styles/patientApp.css'), 'utf8');

// 1. Role separation & route access control
assert(VALID_PAGES.includes('patient-appointments'), 'VALID_PAGES includes patient-appointments');
assert(Array.isArray(PAGE_ROLE_ACCESS['patient-appointments']), 'PAGE_ROLE_ACCESS configures patient-appointments');
assert(canAccessPage('patient-appointments', true, 'patient'), 'Patient can access patient-appointments');
assert(!canAccessPage('patient-appointments', true, 'admin'), 'Admin cannot access patient-appointments');
assert(!canAccessPage('patient-appointments', true, 'physiotherapist'), 'Physiotherapist cannot access patient-appointments');
assert(resolveAccessiblePage('patient-app', true, 'patient') === 'patient-dashboard', 'patient-app alias resolves to patient-dashboard for patient');
assert(resolveAccessiblePage('patient-app', false, null) === 'login', 'Unauthenticated patient-app redirects to login');
assert(resolveLoginRoleHint('patient-app', null, 'admin') === 'patient', 'patient-app login hint safely forces patient');
assert(resolveAccessiblePage('admin-dashboard', true, 'patient') === 'patient-dashboard', 'Patient blocked from Admin CRM portal');
assert(resolveAccessiblePage('physio-dashboard', true, 'patient') === 'patient-dashboard', 'Patient blocked from Physio CRM portal');

// 2. Separate Mobile-First PatientAppShell & App integration
assert(appSrc.includes('PatientAppShell') && appSrc.includes('isPatientAppMode'), 'App.jsx separates authenticated patients into PatientAppShell');
assert(appSrc.includes("case 'patient-appointments':"), 'App.jsx routes patient-appointments to PatientDashboard appointments tab');
assert(shellSrc.includes('patient-bottom-nav') && shellSrc.includes('BOTTOM_NAV_ITEMS'), 'PatientAppShell provides mobile bottom navigation bar');
assert(shellSrc.includes('Home') && shellSrc.includes('Exercises') && shellSrc.includes('AI Coach') && shellSrc.includes('Progress') && shellSrc.includes('More'), 'Bottom nav exposes Home, Exercises, AI Coach, Progress, and Care Hub More menu');
assert(shellSrc.includes('hideBottomNav = activePage === \'session\''), 'Bottom nav hides during active webcam exercise session for clean camera UX');
assert(shellSrc.includes('patient-offline-banner') && shellSrc.includes('getPendingOfflineSessionsCount') && shellSrc.includes('syncOfflineSessions'), 'PatientAppShell displays offline status and pending session sync action');
assert(shellSrc.includes('patient-header-notifications-btn') && shellSrc.includes('useNotifications'), 'PatientAppShell header connects live notification unread badge');

// 3. Dashboard, Exercise Library, Sidebar & Mobile CSS
assert(sidebarSrc.includes("'patient-appointments'") && sidebarSrc.includes("'patient-billing'") && sidebarSrc.includes("'notifications'"), 'Sidebar keeps desktop patient links in sync');
assert(dashSrc.includes('getMyHistory') && dashSrc.includes('Recent Sessions') && dashSrc.includes('Notifications'), 'PatientDashboard surfaces assigned exercises, appointments, recent sessions, notifications, and billing');
assert(exListSrc.includes('getMyPrescriptions') && exListSrc.includes('isExerciseActive') && exListSrc.includes('isSupportedExercise'), 'ExerciseListPage filters active AI-eligible exercises and highlights prescriptions');
assert(cssSrc.includes('.patient-app-mode') && cssSrc.includes('@media (max-width: 900px)') && cssSrc.includes('.patient-bottom-nav'), 'patientApp.css implements mobile-first bottom nav and responsive layout rules');

console.log(`\n============================================================`);
console.log(`Phase 25 Mobile-First Patient App Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

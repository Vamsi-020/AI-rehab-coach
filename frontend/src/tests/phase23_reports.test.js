/**
 * Phase 23 — Advanced Reports & Exports Frontend Tests.
 *
 * Verifies:
 * 1. Role & route isolation for admin-reports and physio-reports
 * 2. Sidebar, App, AdminDashboardPage, PhysioDashboardPage, and ProgressPage wiring
 * 3. AdminReportsPanel & PhysioReportsPanel charts, tables, date filters, CSV/XLSX/PDF export triggers
 * 4. API client endpoints and Blob download calls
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

console.log('\n--- Running Phase 23 Advanced Reports & Exports Tests ---\n');

// 1. RBAC & Routing
assert(
  VALID_PAGES.includes('admin-reports') && VALID_PAGES.includes('physio-reports'),
  'VALID_PAGES includes admin-reports and physio-reports'
);
assert(canAccessPage('admin-reports', true, 'admin') === true, 'admin can access admin-reports');
assert(canAccessPage('admin-reports', true, 'physiotherapist') === false, 'physiotherapist cannot access admin-reports');
assert(canAccessPage('admin-reports', true, 'patient') === false, 'patient cannot access admin-reports');
assert(canAccessPage('physio-reports', true, 'physiotherapist') === true, 'physiotherapist can access physio-reports');
assert(canAccessPage('physio-reports', true, 'therapist') === true, 'therapist can access physio-reports');
assert(canAccessPage('physio-reports', true, 'patient') === false, 'patient cannot access physio-reports');
assert(resolveAccessiblePage('admin-reports', true, 'patient') === 'patient-dashboard', 'patient redirected away from admin-reports');

// 2. Source & UI Integration
const sidebarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Sidebar.jsx'), 'utf8');
const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const adminDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AdminDashboardPage.jsx'), 'utf8');
const physioDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PhysioDashboardPage.jsx'), 'utf8');
const progressSrc = fs.readFileSync(path.resolve(__dirname, '../pages/ProgressPage.jsx'), 'utf8');
const adminReportsSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/reports/AdminReportsPanel.jsx'),
  'utf8'
);
const physioReportsSrc = fs.readFileSync(
  path.resolve(__dirname, '../components/reports/PhysioReportsPanel.jsx'),
  'utf8'
);

assert(
  sidebarSrc.includes("'admin-reports'") && sidebarSrc.includes("'physio-reports'"),
  'Sidebar.jsx links Reports & Exports for Admin and Caseload Reports for Physiotherapist'
);
assert(
  appSrc.includes("case 'admin-reports':") && appSrc.includes("case 'physio-reports':"),
  'App.jsx wires admin-reports and physio-reports routes'
);
assert(adminDashSrc.includes('AdminReportsPanel'), 'AdminDashboardPage renders AdminReportsPanel');
assert(physioDashSrc.includes('PhysioReportsPanel'), 'PhysioDashboardPage renders PhysioReportsPanel');
assert(
  progressSrc.includes('getPatientReports') && progressSrc.includes('My Appointment History'),
  'ProgressPage integrates patient appointment history alongside progress & PDF export'
);
assert(
  adminReportsSrc.includes('Export CSV') &&
    adminReportsSrc.includes('Export Excel (.xlsx)') &&
    adminReportsSrc.includes('Export PDF') &&
    adminReportsSrc.includes('Monthly Comparison') &&
    adminReportsSrc.includes('Yearly Comparison') &&
    adminReportsSrc.includes('<BarChart') &&
    adminReportsSrc.includes('<LineChart'),
  'AdminReportsPanel supports CSV/XLSX/PDF exports, date ranges, Monthly/Yearly views, and SVG charts'
);
assert(
  physioReportsSrc.includes('downloadTherapistPatientPdfReport') &&
    physioReportsSrc.includes('Export PDF') &&
    physioReportsSrc.includes('<BarChart') &&
    physioReportsSrc.includes('<LineChart'),
  'PhysioReportsPanel supports assigned-patient caseload trends and authorized PDF export'
);

// 3. API Client Runtime Checks
const originalFetch = globalThis.fetch;
const originalLocalStorage = globalThis.localStorage;
try {
  globalThis.localStorage = {
    getItem: (k) => (k === 'rehab_token' ? 'mock-jwt-token' : null),
  };
  const calls = [];
  globalThis.fetch = async (url) => {
    calls.push(url);
    return {
      ok: true,
      status: 200,
      json: async () => ({}),
      blob: async () => new Blob(['OK'], { type: 'application/octet-stream' }),
    };
  };

  await clientMod.getAdminReports({ dateFrom: '2026-12-01', dateTo: '2026-12-31', granularity: 'yearly' });
  await clientMod.downloadAdminReportCsv({ section: 'patients', granularity: 'monthly' });
  await clientMod.downloadAdminReportXlsx({ granularity: 'monthly' });
  await clientMod.downloadAdminReportPdf({ granularity: 'monthly' });
  await clientMod.getTherapistReports({ granularity: 'monthly' });
  await clientMod.downloadTherapistPatientPdfReport('pat-1', 'weekly');
  await clientMod.getPatientReports({ period: 'monthly' });
  await clientMod.downloadPatientPersonalPdfReport('weekly');

  assert(calls[0].includes('/reports/admin?') && calls[0].includes('granularity=yearly'), 'getAdminReports hits /reports/admin with filters');
  assert(calls[1].includes('/reports/admin/export/csv?') && calls[1].includes('section=patients'), 'downloadAdminReportCsv hits /reports/admin/export/csv');
  assert(calls[2].includes('/reports/admin/export/xlsx'), 'downloadAdminReportXlsx hits /reports/admin/export/xlsx');
  assert(calls[3].includes('/reports/admin/export/pdf'), 'downloadAdminReportPdf hits /reports/admin/export/pdf');
  assert(calls[4].includes('/reports/therapist'), 'getTherapistReports hits /reports/therapist');
  assert(calls[5].includes('/reports/therapist/patients/pat-1/export/pdf'), 'downloadTherapistPatientPdfReport hits authorized PDF endpoint');
  assert(calls[6].includes('/reports/patient'), 'getPatientReports hits /reports/patient');
  assert(calls[7].includes('/reports/patient/export/pdf'), 'downloadPatientPersonalPdfReport hits /reports/patient/export/pdf');
} finally {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
}

console.log(`\n============================================================`);
console.log(`Phase 23 Reports & Exports Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

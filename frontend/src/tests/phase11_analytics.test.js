/**
 * Phase 11 — Advanced Rehabilitation Analytics & PDF Reporting Frontend Tests.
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

console.log('\n--- Running Phase 11 Advanced Analytics & PDF Frontend Tests ---\n');

const clientSrc = fs.readFileSync(path.resolve(__dirname, '../api/client.js'), 'utf8');
const progressSrc = fs.readFileSync(path.resolve(__dirname, '../pages/ProgressPage.jsx'), 'utf8');
const physioDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PhysioDashboardPage.jsx'), 'utf8');
const reviewSrc = fs.readFileSync(path.resolve(__dirname, '../components/therapist/PatientProgressReview.jsx'), 'utf8');
const adminDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AdminDashboardPage.jsx'), 'utf8');

// 1. API client exports & endpoints
assert(
  clientSrc.includes('export async function getMyAnalytics(period') &&
    clientSrc.includes('export async function downloadMyProgressPdf') &&
    clientSrc.includes('/progress/report/pdf'),
  'client.js exports period-aware getMyAnalytics and downloadMyProgressPdf'
);
assert(
  clientSrc.includes('export async function getTherapistAnalytics') &&
    clientSrc.includes('/therapist/analytics') &&
    clientSrc.includes('export async function downloadPatientProgressPdf') &&
    clientSrc.includes('/report/pdf'),
  'client.js exports getTherapistAnalytics and downloadPatientProgressPdf'
);
assert(
  clientSrc.includes('export async function getAdminAnalytics') &&
    clientSrc.includes('/admin/analytics'),
  'client.js exports getAdminAnalytics targeting /admin/analytics'
);

// 2. Patient ProgressPage daily/weekly/monthly, unavailable metrics, and PDF
assert(
  progressSrc.includes('Daily (24h)') &&
    progressSrc.includes('Weekly (7d)') &&
    progressSrc.includes('Monthly (30d)'),
  'ProgressPage supports Daily, Weekly, and Monthly reporting views'
);
assert(
  progressSrc.includes('measured_form_accuracy_pct') &&
    progressSrc.includes('Unavailable') &&
    progressSrc.includes('unavailable_notices'),
  'ProgressPage displays measured accuracy and explicit Unavailable notices'
);
assert(
  progressSrc.includes('prescribed_reps_total') &&
    progressSrc.includes('incomplete_sessions_count') &&
    progressSrc.includes('missed_routines_count'),
  'ProgressPage surfaces prescribed vs completed volume and incomplete/missed routine metrics'
);
assert(
  progressSrc.includes('Download PDF Report') && progressSrc.includes('handleDownloadPdf'),
  'ProgressPage includes downloadable PDF report button'
);

// 3. Physiotherapist Dashboard & PatientProgressReview analytics
assert(
  physioDashSrc.includes('getTherapistAnalytics') &&
    physioDashSrc.includes('Needs Review') &&
    physioDashSrc.includes('review_reasons'),
  'PhysioDashboardPage highlights assigned patients needing progress review'
);
assert(
  reviewSrc.includes('downloadPatientProgressPdf') &&
    reviewSrc.includes('measured_form_accuracy_pct') &&
    reviewSrc.includes('prescribed_reps_total') &&
    reviewSrc.includes("'Unavailable'") &&
    reviewSrc.includes('Daily (24h)') &&
    reviewSrc.includes('Weekly (7d)') &&
    reviewSrc.includes('Monthly (30d)') &&
    reviewSrc.includes('All Time'),
  'PatientProgressReview preserves all four time filters, measured metrics, Unavailable fallback, and PDF export'
);
assert(
  !reviewSrc.includes('incomplete_sessions_count') &&
    !reviewSrc.includes('missed_routines_count') &&
    reviewSrc.includes('filteredReviewReasons') &&
    reviewSrc.includes('filteredNotices') &&
    reviewSrc.includes("excluded from quality averages"),
  'PatientProgressReview hides incomplete sessions, missed scheduled days, and excluded-from-quality-averages indicators'
);

// 4. Admin Dashboard Clinic Analytics
assert(
  adminDashSrc.includes('getAdminAnalytics') &&
    adminDashSrc.includes('Clinic Analytics') &&
    adminDashSrc.includes('exercise_usage') &&
    adminDashSrc.includes('therapist_activity'),
  'AdminDashboardPage renders clinic analytics, exercise usage, and therapist activity tables'
);

console.log(`\n============================================================`);
console.log(`Phase 11 Analytics Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

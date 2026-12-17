/**
 * Phase 21 — Clinic Billing and Payment Management Frontend Tests.
 *
 * Verifies:
 * 1. Route & role isolation for admin-billing and patient-billing
 * 2. Sidebar, App, AdminDashboardPage, PatientDashboard, and PatientProgressReview integration
 * 3. Billing UI panels & modals (revenue analytics, invoice form, payment recording, PDF download, read-only guards)
 * 4. API client billing endpoints & Blob PDF download invocation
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

console.log('\n--- Running Phase 21 Clinic Billing & Payment Tests ---\n');

// 1. Role & Route Isolation
assert(
  VALID_PAGES.includes('admin-billing') && VALID_PAGES.includes('patient-billing'),
  'VALID_PAGES includes admin-billing and patient-billing'
);
assert(canAccessPage('admin-billing', true, 'admin') === true, 'admin can access admin-billing');
assert(canAccessPage('admin-billing', true, 'physiotherapist') === false, 'physiotherapist cannot access admin-billing');
assert(canAccessPage('admin-billing', true, 'patient') === false, 'patient cannot access admin-billing');
assert(canAccessPage('patient-billing', true, 'patient') === true, 'patient can access patient-billing');
assert(canAccessPage('patient-billing', true, 'admin') === false, 'admin redirected from patient-billing');
assert(canAccessPage('patient-billing', true, 'physiotherapist') === false, 'physiotherapist cannot access patient-billing');
assert(resolveAccessiblePage('admin-billing', true, 'patient') === 'patient-dashboard', 'patient redirected from admin-billing to patient-dashboard');

// 2. Portal & Component Integration
const sidebarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Sidebar.jsx'), 'utf8');
const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');
const adminDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AdminDashboardPage.jsx'), 'utf8');
const patientDashSrc = fs.readFileSync(path.resolve(__dirname, '../pages/PatientDashboard.jsx'), 'utf8');
const progressReviewSrc = fs.readFileSync(path.resolve(__dirname, '../components/therapist/PatientProgressReview.jsx'), 'utf8');
const adminBillingSrc = fs.readFileSync(path.resolve(__dirname, '../components/billing/AdminBillingPanel.jsx'), 'utf8');
const patientBillingSrc = fs.readFileSync(path.resolve(__dirname, '../components/billing/PatientBillingPanel.jsx'), 'utf8');
const billingModalsSrc = fs.readFileSync(path.resolve(__dirname, '../components/billing/BillingModals.jsx'), 'utf8');

assert(
  sidebarSrc.includes("'admin-billing'") && sidebarSrc.includes("'patient-billing'") && sidebarSrc.includes("'My Billing'"),
  'Sidebar.jsx exposes Billing & Payments for Admin and My Billing for Patient'
);
assert(
  appSrc.includes("case 'admin-billing':") && appSrc.includes("case 'patient-billing':"),
  'App.jsx wires admin-billing and patient-billing routes cleanly'
);
assert(
  adminDashSrc.includes('AdminBillingPanel') && adminDashSrc.includes('Billing & Payments'),
  'AdminDashboardPage integrates AdminBillingPanel'
);
assert(
  patientDashSrc.includes('PatientBillingPanel') && patientDashSrc.includes('My Billing'),
  'PatientDashboard integrates read-only PatientBillingPanel'
);
assert(
  progressReviewSrc.includes('getPatientBillingSummary') &&
    progressReviewSrc.includes('Patient Billing Summary (Read-Only)') &&
    !progressReviewSrc.includes('recordBillingPayment') &&
    !progressReviewSrc.includes('createBillingInvoice'),
  'PatientProgressReview shows read-only assigned patient billing summary without mutation controls'
);
assert(
  adminBillingSrc.includes('Total Revenue Billed') &&
    adminBillingSrc.includes('Total Collected') &&
    adminBillingSrc.includes('Pending Payments') &&
    adminBillingSrc.includes('Outstanding Balance') &&
    adminBillingSrc.includes('Monthly Revenue Analytics') &&
    adminBillingSrc.includes('Patient Billing Directory'),
  'AdminBillingPanel displays revenue analytics, balances, and patient billing directory'
);
assert(
  patientBillingSrc.includes('getMyBilling') &&
    patientBillingSrc.includes('Download PDF') &&
    !patientBillingSrc.includes('createBillingInvoice') &&
    !patientBillingSrc.includes('recordBillingPayment'),
  'PatientBillingPanel supports read-only invoices, payment history, and PDF download without edits'
);
assert(
  billingModalsSrc.includes('Cash') &&
    billingModalsSrc.includes('UPI') &&
    billingModalsSrc.includes('Bank Transfer') &&
    billingModalsSrc.includes('Card') &&
    billingModalsSrc.includes('never enter full card numbers') &&
    billingModalsSrc.includes('idempotencyKey'),
  'BillingModals supports manual payment methods, idempotency protection, and card credential warnings'
);

// 3. API Client Runtime Behavior Checks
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
      json: async () => ({ invoices: [], payments: [], total: 0 }),
      blob: async () => new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
    };
  };

  await clientMod.getAdminBillingDashboard();
  await clientMod.getBillingInvoices({ statusFilter: 'partial', search: 'alice' });
  await clientMod.createBillingInvoice({ patient_id: 'p1', description: 'PT Visit', quantity: 2, unit_price: 50 });
  await clientMod.updateBillingInvoice('inv-1', { unit_price: 60 });
  await clientMod.recordBillingPayment('inv-1', { amount: 40, payment_method: 'upi', idempotency_key: 'k1' });
  await clientMod.voidBillingInvoice('inv-1', 'Error');
  await clientMod.getMyBilling();
  await clientMod.getPatientBillingSummary('p1');
  await clientMod.downloadInvoicePdf('inv-1', 'INV-001');

  assert(calls[0].url.endsWith('/billing/dashboard') && calls[0].method === 'GET', 'getAdminBillingDashboard calls GET /billing/dashboard');
  assert(calls[1].url.includes('/billing/invoices?') && calls[1].url.includes('status_filter=partial'), 'getBillingInvoices serializes query params');
  assert(calls[2].url.endsWith('/billing/invoices') && calls[2].method === 'POST', 'createBillingInvoice calls POST /billing/invoices');
  assert(calls[3].url.endsWith('/billing/invoices/inv-1') && calls[3].method === 'PATCH', 'updateBillingInvoice calls PATCH /billing/invoices/{id}');
  assert(calls[4].url.endsWith('/billing/invoices/inv-1/payments') && calls[4].method === 'POST', 'recordBillingPayment calls POST /billing/invoices/{id}/payments');
  assert(calls[5].url.endsWith('/billing/invoices/inv-1/void') && calls[5].method === 'POST', 'voidBillingInvoice calls POST /billing/invoices/{id}/void');
  assert(calls[6].url.endsWith('/billing/my') && calls[6].method === 'GET', 'getMyBilling calls GET /billing/my');
  assert(calls[7].url.endsWith('/billing/patients/p1/summary') && calls[7].method === 'GET', 'getPatientBillingSummary calls GET /billing/patients/{id}/summary');
  assert(calls[8].url.endsWith('/billing/invoices/inv-1/pdf') && calls[8].method === 'GET', 'downloadInvoicePdf calls GET /billing/invoices/{id}/pdf');
} finally {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
}

console.log(`\n============================================================`);
console.log(`Phase 21 Billing Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

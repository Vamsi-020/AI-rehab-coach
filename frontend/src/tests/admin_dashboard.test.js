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

console.log(`\n============================================================`);
console.log(`Step 2 Admin Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

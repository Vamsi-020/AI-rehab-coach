/**
 * Phase 24 — Unified Notifications & Communication Enhancements Frontend Tests
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  VALID_PAGES,
  PAGE_ROLE_ACCESS,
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

console.log('\n--- Running Phase 24 Notifications & Communication Tests ---\n');

const clientSrc = fs.readFileSync(path.resolve(__dirname, '../api/client.js'), 'utf8');
const contextSrc = fs.readFileSync(path.resolve(__dirname, '../context/NotificationContext.jsx'), 'utf8');
const navbarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Navbar.jsx'), 'utf8');
const sidebarSrc = fs.readFileSync(path.resolve(__dirname, '../components/common/Sidebar.jsx'), 'utf8');
const pageSrc = fs.readFileSync(path.resolve(__dirname, '../pages/NotificationsPage.jsx'), 'utf8');
const appSrc = fs.readFileSync(path.resolve(__dirname, '../App.jsx'), 'utf8');

// 1. Role & route access protection
assert(VALID_PAGES.includes('notifications'), 'VALID_PAGES includes notifications route');
assert(Array.isArray(PAGE_ROLE_ACCESS.notifications), 'PAGE_ROLE_ACCESS defines notifications permissions');
assert(canAccessPage('notifications', true, 'admin'), 'Admin can access unified Notification Center');
assert(canAccessPage('notifications', true, 'physiotherapist'), 'Physiotherapist can access unified Notification Center');
assert(canAccessPage('notifications', true, 'therapist'), 'Therapist can access unified Notification Center');
assert(canAccessPage('notifications', true, 'patient'), 'Patient can access unified Notification Center');
assert(!canAccessPage('notifications', false, null), 'Unauthenticated user cannot access Notification Center');
assert(resolveAccessiblePage('notifications', false, null) === 'login', 'Unauthenticated notifications request redirects to login');

// 2. API client endpoints
assert(clientSrc.includes('export async function getNotifications'), 'client.js exports getNotifications');
assert(clientSrc.includes('export async function getUnreadNotificationCount'), 'client.js exports getUnreadNotificationCount');
assert(clientSrc.includes('export async function markNotificationRead'), 'client.js exports markNotificationRead');
assert(clientSrc.includes('export async function markAllNotificationsRead'), 'client.js exports markAllNotificationsRead');
assert(clientSrc.includes('export async function getNotificationPreferences'), 'client.js exports getNotificationPreferences');
assert(clientSrc.includes('export async function updateNotificationPreferences'), 'client.js exports updateNotificationPreferences');
assert(clientSrc.includes('/notifications/read-all') && clientSrc.includes('/notifications/preferences'), 'client.js targets read-all and preferences endpoints');

// 3. NotificationContext polling & category metadata
assert(contextSrc.includes('NOTIFICATION_POLL_INTERVAL_MS') && contextSrc.includes('setInterval'), 'NotificationContext implements polling interval');
assert(contextSrc.includes('visibilitychange'), 'NotificationContext refreshes on tab visibility return');
assert(contextSrc.includes('resolveNotificationCategory') && contextSrc.includes('getNotificationBadgeMeta'), 'NotificationContext exports category resolution helpers');
assert(
  contextSrc.includes('appointments') &&
    contextSrc.includes('billing') &&
    contextSrc.includes('rehabilitation') &&
    contextSrc.includes('progress'),
  'NotificationContext defines all 4 notification categories'
);

// 4. Unified Navbar, Sidebar, NotificationsPage & App wiring
assert(navbarSrc.includes('useNotifications') && navbarSrc.includes('notification-bell-btn') && navbarSrc.includes('notification-badge'), 'Navbar bell and badge consume NotificationContext');
assert(navbarSrc.includes('open-notification-center-btn') && navbarSrc.includes('popover-mark-all-read-btn'), 'Navbar popover links to Notification Center and supports Mark all read');
assert((sidebarSrc.match(/id:\s*'notifications'/g) || []).length === 3, 'Sidebar includes Notifications navigation item for Admin, Physio, and Patient');
assert(pageSrc.includes('Notification Preferences') && pageSrc.includes('notif-center-mark-all-btn'), 'NotificationsPage includes preferences controls and mark-all-read');
assert(pageSrc.includes('No notifications to show') && pageSrc.includes('Try Again') && pageSrc.includes('notif-center-grid'), 'NotificationsPage handles empty, error, and mobile-responsive layouts');
assert(appSrc.includes('NotificationProvider') && appSrc.includes("case 'notifications':"), 'App.jsx mounts NotificationProvider and notifications page route');

console.log(`\n============================================================`);
console.log(`Phase 24 Notifications Frontend Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

/**
 * Role normalization, dashboard routing, and route-access helpers aligned with
 * backend UserRole values:
 * - patient
 * - physiotherapist
 * - therapist
 * - admin
 */

export const ADMIN_ROLES = ['admin'];
export const PHYSIO_ROLES = ['physiotherapist', 'therapist'];
export const CLINICIAN_ROLES = ['physiotherapist', 'therapist', 'admin'];
export const PATIENT_ROLES = ['patient'];

export const VALID_PAGES = [
  'landing',
  'login',
  'register',
  'admin-dashboard',
  'physio-dashboard',
  'patient-dashboard',
  'exercises',
  'session',
  'session-results',
  'progress',
];

export const PUBLIC_PAGES = ['landing', 'login', 'register', 'exercises'];

export const PAGE_ROLE_ACCESS = {
  'admin-dashboard': ADMIN_ROLES,
  'physio-dashboard': PHYSIO_ROLES,
  'patient-dashboard': PATIENT_ROLES,
  session: PATIENT_ROLES,
  'session-results': PATIENT_ROLES,
  progress: ['patient', 'physiotherapist', 'therapist'],
};

/**
 * Normalize a role string for safe comparison.
 * @param {string|null|undefined} role
 * @returns {string}
 */
export function normalizeRole(role) {
  return String(role || '').trim().toLowerCase();
}

/**
 * Return true if the role represents an administrator account.
 * @param {string|null|undefined} role
 * @returns {boolean}
 */
export function isAdminRole(role) {
  return ADMIN_ROLES.includes(normalizeRole(role));
}

/**
 * Return true if the role represents a physiotherapist or therapist account.
 * @param {string|null|undefined} role
 * @returns {boolean}
 */
export function isPhysioRole(role) {
  return PHYSIO_ROLES.includes(normalizeRole(role));
}

/**
 * Return true if the role represents a patient account.
 * @param {string|null|undefined} role
 * @returns {boolean}
 */
export function isPatientRole(role) {
  return PATIENT_ROLES.includes(normalizeRole(role));
}

/**
 * Return true if the role represents a clinician or administrator account.
 * Preserved for backwards compatibility with backend require_clinician_user.
 * @param {string|null|undefined} role
 * @returns {boolean}
 */
export function isClinicianRole(role) {
  return CLINICIAN_ROLES.includes(normalizeRole(role));
}

/**
 * Return the default dashboard page identifier for a given user role.
 * - admin -> 'admin-dashboard'
 * - physiotherapist / therapist -> 'physio-dashboard'
 * - patient -> 'patient-dashboard'
 * @param {string|null|undefined} role
 * @returns {'admin-dashboard'|'physio-dashboard'|'patient-dashboard'}
 */
export function getDefaultDashboardPage(role) {
  const normalized = normalizeRole(role);
  if (isAdminRole(normalized)) return 'admin-dashboard';
  if (isPhysioRole(normalized)) return 'physio-dashboard';
  return 'patient-dashboard';
}

/**
 * Return a human-readable display label for a backend role value.
 * @param {string|null|undefined} role
 * @returns {string}
 */
export function getRoleDisplayLabel(role) {
  switch (normalizeRole(role)) {
    case 'physiotherapist':
      return 'Physiotherapist';
    case 'therapist':
      return 'Therapist';
    case 'admin':
      return 'Administrator';
    case 'patient':
      return 'Rehabilitation Patient';
    default:
      return 'Guest';
  }
}

/**
 * Check whether the current auth state and role are permitted to view `page`.
 * @param {string} page
 * @param {boolean} isAuthenticated
 * @param {string|null|undefined} role
 * @returns {boolean}
 */
export function canAccessPage(page, isAuthenticated, role) {
  if (!VALID_PAGES.includes(page)) return false;
  if (PUBLIC_PAGES.includes(page)) return true;

  const normalizedRole = normalizeRole(role);
  if (!isAuthenticated || !normalizedRole) return false;

  const allowedRoles = PAGE_ROLE_ACCESS[page];
  if (!allowedRoles) return false;
  return allowedRoles.includes(normalizedRole);
}

/**
 * Resolve the target page after applying authentication and role access guards:
 * - Unknown pages -> 'landing'
 * - Unauthenticated users on protected pages -> 'login'
 * - Authenticated users on 'login' or 'register' -> their role dashboard
 * - Authenticated users accessing another role's page -> their role dashboard
 *
 * @param {string} requestedPage
 * @param {boolean} isAuthenticated
 * @param {string|null|undefined} role
 * @returns {string}
 */
export function resolveAccessiblePage(requestedPage, isAuthenticated, role) {
  const page = VALID_PAGES.includes(requestedPage) ? requestedPage : 'landing';
  const normalizedRole = normalizeRole(role);
  const hasValidAuth = Boolean(isAuthenticated && normalizedRole);

  if (hasValidAuth && (page === 'login' || page === 'register')) {
    return getDefaultDashboardPage(normalizedRole);
  }

  if (PUBLIC_PAGES.includes(page)) {
    return page;
  }

  if (!hasValidAuth) {
    return 'login';
  }

  if (!canAccessPage(page, true, normalizedRole)) {
    return getDefaultDashboardPage(normalizedRole);
  }

  return page;
}

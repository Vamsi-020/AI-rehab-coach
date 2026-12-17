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
  'about',
  'role-select',
  'login',
  'register',
  'admin-dashboard',
  'admin-exercises',
  'admin-appointments',
  'admin-billing',
  'admin-clinic-settings',
  'admin-reports',
  'physio-dashboard',
  'physio-appointments',
  'physio-reports',
  'patient-dashboard',
  'patient-appointments',
  'patient-billing',
  'exercises',
  'session',
  'session-results',
  'progress',
  'notifications',
];

export const PUBLIC_PAGES = ['landing', 'about', 'role-select', 'login', 'register'];

export const PAGE_ROLE_ACCESS = {
  'admin-dashboard': ADMIN_ROLES,
  'admin-exercises': ADMIN_ROLES,
  'admin-appointments': ADMIN_ROLES,
  'admin-billing': ADMIN_ROLES,
  'admin-clinic-settings': ADMIN_ROLES,
  'admin-reports': ADMIN_ROLES,
  'physio-dashboard': PHYSIO_ROLES,
  'physio-appointments': PHYSIO_ROLES,
  'physio-reports': PHYSIO_ROLES,
  'patient-dashboard': PATIENT_ROLES,
  'patient-appointments': PATIENT_ROLES,
  'patient-billing': PATIENT_ROLES,
  exercises: ['patient', 'physiotherapist', 'therapist', 'admin'],
  session: PATIENT_ROLES,
  'session-results': PATIENT_ROLES,
  progress: ['patient', 'physiotherapist', 'therapist'],
  notifications: ['patient', 'physiotherapist', 'therapist', 'admin'],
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
 * Return true if the role matches one of the recognized backend roles.
 * @param {string|null|undefined} role
 * @returns {boolean}
 */
export function isValidRole(role) {
  const normalized = normalizeRole(role);
  return isAdminRole(normalized) || isPhysioRole(normalized) || isPatientRole(normalized);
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
 * Resolve the post-login dashboard strictly from the authenticated user's
 * server-verified role (never trusting a client-side role tab selection).
 * Throws if the authenticated session lacks a valid recognized role.
 *
 * @param {{ role?: string }|null|undefined} authenticatedUser
 * @returns {'admin-dashboard'|'physio-dashboard'|'patient-dashboard'}
 */
export function resolvePostLoginPage(authenticatedUser) {
  const actualRole = normalizeRole(authenticatedUser?.role);
  if (!isValidRole(actualRole)) {
    throw new Error('Authenticated session does not contain a valid user role.');
  }
  return getDefaultDashboardPage(actualRole);
}

/**
 * Resolve the authorized destination when an authenticated user clicks
 * "Browse Active Exercises", keeping role separation intact:
 * - patient -> 'exercises' (Patient Exercise Library)
 * - physiotherapist / therapist -> 'physio-dashboard' (Physiotherapist Dashboard)
 * - admin -> 'admin-dashboard' (Admin Dashboard)
 * - unauthenticated / invalid -> 'landing' (Role-Selection flow)
 *
 * @param {boolean} isAuthenticated
 * @param {string|null|undefined} role
 * @returns {'exercises'|'physio-dashboard'|'admin-dashboard'|'landing'}
 */
export function getAuthorizedExerciseRoute(isAuthenticated, role) {
  const normalized = normalizeRole(role);
  if (!isAuthenticated || !isValidRole(normalized)) {
    return 'role-select';
  }
  if (isAdminRole(normalized)) return 'admin-dashboard';
  if (isPhysioRole(normalized)) return 'physio-dashboard';
  return 'exercises';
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
  if (!isAuthenticated || !isValidRole(normalizedRole)) return false;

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
  const normalizedRequest = requestedPage === 'patient-app' ? 'patient-dashboard' : requestedPage;
  const page = VALID_PAGES.includes(normalizedRequest) ? normalizedRequest : 'landing';
  const normalizedRole = normalizeRole(role);
  const hasValidAuth = Boolean(isAuthenticated && isValidRole(normalizedRole));

  if (hasValidAuth && (page === 'role-select' || page === 'login' || page === 'register')) {
    return getDefaultDashboardPage(normalizedRole);
  }

  if (PUBLIC_PAGES.includes(page)) {
    return page;
  }

  if (!hasValidAuth) {
    // Route unauthenticated requests for exercises to dedicated role-selection view
    // so visitors can choose Admin, Physiotherapist, or Patient immediately.
    return page === 'exercises' ? 'role-select' : 'login';
  }

  if (!canAccessPage(page, true, normalizedRole)) {
    return getDefaultDashboardPage(normalizedRole);
  }

  return page;
}

/**
 * Determine which role option should be preselected on the Login screen when navigating
 * or being redirected to 'login'. Never defaults to 'admin' for patient/neutral targets.
 *
 * @param {string} requestedPage
 * @param {{ role?: string }|null|undefined} payload
 * @param {string|null|undefined} [fallbackRole='patient']
 * @returns {'patient'|'physiotherapist'|'admin'}
 */
export function resolveLoginRoleHint(requestedPage, payload = null, fallbackRole = 'patient') {
  const explicit = normalizeRole(payload?.role);
  if (explicit === 'admin') return 'admin';
  if (explicit === 'physiotherapist' || explicit === 'therapist') return 'physiotherapist';
  if (explicit === 'patient') return 'patient';

  if (
    requestedPage === 'admin-dashboard' ||
    requestedPage === 'admin-exercises' ||
    requestedPage === 'admin-appointments' ||
    requestedPage === 'admin-billing' ||
    requestedPage === 'admin-clinic-settings' ||
    requestedPage === 'admin-reports'
  ) {
    return 'admin';
  }
  if (
    requestedPage === 'physio-dashboard' ||
    requestedPage === 'physio-appointments' ||
    requestedPage === 'physio-reports'
  ) {
    return 'physiotherapist';
  }
  if (
    requestedPage === 'patient-app' ||
    requestedPage === 'patient-dashboard' ||
    requestedPage === 'patient-appointments' ||
    requestedPage === 'patient-billing' ||
    requestedPage === 'session' ||
    requestedPage === 'session-results' ||
    requestedPage === 'progress'
  ) {
    return 'patient';
  }

  const normalizedFallback = normalizeRole(fallbackRole);
  if (normalizedFallback === 'admin') return 'admin';
  if (normalizedFallback === 'physiotherapist' || normalizedFallback === 'therapist') {
    return 'physiotherapist';
  }
  return 'patient';
}

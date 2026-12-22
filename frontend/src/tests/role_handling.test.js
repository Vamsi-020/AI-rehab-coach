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
  PUBLIC_PAGES,
  normalizeRole,
  isAdminRole,
  isPhysioRole,
  isPatientRole,
  isClinicianRole,
  isValidRole,
  getDefaultDashboardPage,
  getAuthorizedExerciseRoute,
  getRoleDisplayLabel,
  canAccessPage,
  resolveAccessiblePage,
  resolvePostLoginPage,
  resolveLoginRoleHint,
} from '../utils/roles.js';
import {
  isValidEmail,
  validateLoginFields,
  validateRegistrationFields,
} from '../utils/authValidation.js';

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

for (const pub of ['landing', 'about', 'role-select', 'login', 'register']) {
  assert(canAccessPage(pub, false, null) === true, `Unauthenticated can access public page ${pub}`);
  assert(resolveAccessiblePage(pub, false, null) === pub, `Unauthenticated stays on ${pub}`);
}
assert(resolveAccessiblePage('about', true, 'patient') === 'about', 'Authenticated patient can view About page');
assert(resolveAccessiblePage('about', true, 'physiotherapist') === 'about', 'Authenticated physiotherapist can view About page');
assert(resolveAccessiblePage('about', true, 'admin') === 'about', 'Authenticated admin can view About page');

assert(!PUBLIC_PAGES.includes('exercises'), 'exercises is NOT in PUBLIC_PAGES');
assert(canAccessPage('exercises', false, null) === false, 'Unauthenticated cannot access exercises directly');
assert(resolveAccessiblePage('exercises', false, null) === 'role-select', 'Unauthenticated direct access to exercises redirects to dedicated role-select flow');
assert(resolveAccessiblePage('exercises', true, null) === 'role-select', 'Session without verified role on exercises redirects to role-select');
assert(getAuthorizedExerciseRoute(false, null) === 'role-select', 'Unauthenticated Browse Active Exercises routes to role-select');
assert(getAuthorizedExerciseRoute(false, 'patient') === 'role-select', 'Unauthenticated with stale role string routes to role-select');
assert(resolveAccessiblePage('role-select', true, 'patient') === 'patient-dashboard', 'Authenticated patient on role-select -> patient-dashboard');
assert(resolveAccessiblePage('role-select', true, 'physiotherapist') === 'physio-dashboard', 'Authenticated physiotherapist on role-select -> physio-dashboard');
assert(resolveAccessiblePage('role-select', true, 'admin') === 'admin-dashboard', 'Authenticated admin on role-select -> admin-dashboard');
assert(getAuthorizedExerciseRoute(true, 'patient') === 'exercises', 'Authenticated patient Browse Active Exercises routes to exercises library');
assert(getAuthorizedExerciseRoute(true, 'physiotherapist') === 'physio-dashboard', 'Authenticated physiotherapist Browse Active Exercises routes to physio-dashboard');
assert(getAuthorizedExerciseRoute(true, 'therapist') === 'physio-dashboard', 'Authenticated therapist Browse Active Exercises routes to physio-dashboard');
assert(getAuthorizedExerciseRoute(true, 'admin') === 'admin-dashboard', 'Authenticated admin Browse Active Exercises routes to admin-dashboard');
assert(canAccessPage('exercises', true, 'patient') && canAccessPage('exercises', true, 'physiotherapist') && canAccessPage('exercises', true, 'therapist') && canAccessPage('exercises', true, 'admin'), 'Authenticated roles can view authorized exercises route');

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
assert(
  !appSrc.includes('demo-quickbar') && !appSrc.includes('Switch Page View'),
  'App.jsx removes Dev Mode quickbar and Switch Page View toolbar cleanly'
);

assert(loginSrc.includes('getDefaultDashboardPage'), 'LoginPage.jsx routes via getDefaultDashboardPage');
assert(loginSrc.includes('resolvePostLoginPage'), 'LoginPage.jsx validates and redirects via resolvePostLoginPage');
assert(loginSrc.includes("id: 'admin'") && loginSrc.includes("label: 'Admin'"), 'LoginPage.jsx includes Admin login option');
assert(loginSrc.includes("id: 'patient'") && loginSrc.includes("id: 'physiotherapist'"), 'LoginPage.jsx preserves Patient and Physiotherapist login options');
assert(!loginSrc.includes('login(email, password,'), 'LoginPage.jsx does not pass selected role tab into login()');
assert(!loginSrc.includes("role === 'physio'"), 'LoginPage.jsx does not use mismatched physio role string');

// Post-login role validation & redirect tests
assert(isValidRole('admin') && isValidRole('physiotherapist') && isValidRole('therapist') && isValidRole('patient'), 'isValidRole accepts recognized backend roles');
assert(!isValidRole('') && !isValidRole(null) && !isValidRole('superuser'), 'isValidRole rejects invalid roles');
assert(resolvePostLoginPage({ role: 'admin' }) === 'admin-dashboard', 'resolvePostLoginPage routes admin to admin-dashboard');
assert(resolvePostLoginPage({ role: 'physiotherapist' }) === 'physio-dashboard', 'resolvePostLoginPage routes physiotherapist to physio-dashboard');
assert(resolvePostLoginPage({ role: 'therapist' }) === 'physio-dashboard', 'resolvePostLoginPage routes therapist to physio-dashboard');
assert(resolvePostLoginPage({ role: 'patient' }) === 'patient-dashboard', 'resolvePostLoginPage routes patient to patient-dashboard');

let missingRoleRejected = false;
try {
  resolvePostLoginPage({ role: 'unknown_role' });
} catch {
  missingRoleRejected = true;
}
assert(missingRoleRejected, 'resolvePostLoginPage rejects missing or unknown session roles');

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
assert(authCtxSrc.includes('api.getMe()') && authCtxSrc.includes('isValidRole('), 'AuthContext.jsx validates active session and role against /auth/me');

// 6. Login role hint resolution & stale-role prevention (Admin -> Patient Dashboard bug fix)
assert(resolveLoginRoleHint('login', { role: 'patient' }, 'admin') === 'patient', 'Explicit patient payload overrides prior admin hint');
assert(resolveLoginRoleHint('patient-dashboard', null, 'admin') === 'patient', 'Redirecting unauthenticated patient-dashboard resets stale admin hint to patient');
assert(resolveLoginRoleHint('login', { role: 'admin' }, 'patient') === 'admin', 'Clicking Admin role selects admin login');
assert(resolveLoginRoleHint('login', { role: 'physiotherapist' }, 'patient') === 'physiotherapist', 'Clicking Physiotherapist role selects physiotherapist login');
assert(resolveLoginRoleHint('physio-dashboard', null, 'patient') === 'physiotherapist', 'Redirecting unauthenticated physio-dashboard selects physiotherapist');
assert(resolveLoginRoleHint('admin-dashboard', null, 'patient') === 'admin', 'Redirecting unauthenticated admin-dashboard selects admin');
assert(resolveLoginRoleHint('login', null, 'patient') === 'patient', 'Neutral login defaults safely to patient');
assert(resolveLoginRoleHint('login', null, 'admin') === 'admin', 'Persisted refresh fallback retains explicit stored login role when reloading #login');

const landingSrc = fs.readFileSync(path.resolve(__dirname, '../pages/LandingPage.jsx'), 'utf8');
const aboutSrc = fs.readFileSync(path.resolve(__dirname, '../pages/AboutPage.jsx'), 'utf8');
assert(
  landingSrc.includes('RehabHeroAnimation') &&
    landingSrc.includes('Select Your Role') &&
    !landingSrc.includes('Clinical Precision Meets Artificial Intelligence') &&
    !landingSrc.includes('How It Works') &&
    !landingSrc.includes('Ready to Explore the Platform?'),
  'LandingPage contains only the opening animation, Select Your Role heading/description, and three role cards'
);
const s1Idx = aboutSrc.indexOf('Clinical Precision Meets Artificial Intelligence');
const s2Idx = aboutSrc.indexOf('How It Works');
const s3Idx = aboutSrc.indexOf('Ready to Explore the Platform?');
assert(
  s1Idx !== -1 &&
    s2Idx !== -1 &&
    s3Idx !== -1 &&
    s1Idx < s2Idx &&
    s2Idx < s3Idx &&
    aboutSrc.includes('Computer Vision Pose Tracking') &&
    aboutSrc.includes('Immediate Form Correction') &&
    aboutSrc.includes('Range of Motion (ROM) Analytics') &&
    aboutSrc.includes('Physiotherapist Prescription Portal') &&
    aboutSrc.includes('Go to Patient Dashboard') &&
    aboutSrc.includes('handleExplorePlatform') &&
    aboutSrc.includes('getDefaultDashboardPage(user?.role)') &&
    aboutSrc.includes("onNavigate('role-select', { reason: 'signin' })"),
  'AboutPage contains the three moved sections in order with auth/role-verified Go to Patient Dashboard flow'
);
assert(
  appSrc.includes('rehab_login_role_hint') && appSrc.includes('resolveLoginRoleHint'),
  'App.jsx persists and resolves login role hint across navigation and refresh'
);

// 7. Single selected role display on LoginPage (three-role switcher removed)
assert(
  !loginSrc.includes('auth-role-tabs') &&
    !loginSrc.includes('role="tablist"') &&
    !loginSrc.includes('Select Your Role'),
  'LoginPage.jsx removes the three-role switcher tabs completely'
);
assert(
  loginSrc.includes('auth-selected-role-indicator') &&
    loginSrc.includes('Welcome Back, Admin') &&
    loginSrc.includes('Sign in to access your clinic administration workspace.') &&
    loginSrc.includes('Sign In as Admin') &&
    loginSrc.includes('Welcome Back, Physiotherapist') &&
    loginSrc.includes('Sign in to access your physiotherapy workspace.') &&
    loginSrc.includes('Sign In as Physiotherapist') &&
    loginSrc.includes('Welcome Back, Patient') &&
    loginSrc.includes('Sign in to access your rehabilitation workspace.') &&
    loginSrc.includes('Sign In as Patient'),
  'LoginPage.jsx renders exact headings, subtitles, and buttons for only the selected role'
);
assert(
  loginSrc.includes('ROLE_CONFIGS.find((opt) => opt.id === initialRole) || ROLE_CONFIGS[0]') &&
    loginSrc.includes("selectedOption.id === 'patient'"),
  'LoginPage.jsx falls back safely to patient (never admin) when role is missing/invalid and scopes Register Here cleanly to patient'
);

// 8. Navbar Home/About links, App route handling, AuthContext server verification & ExerciseListPage defense-in-depth
const exerciseListSrc = fs.readFileSync(path.resolve(__dirname, '../pages/ExerciseListPage.jsx'), 'utf8');
assert(
  navbarSrc.includes("handleNav('landing')") &&
    navbarSrc.includes('Home') &&
    navbarSrc.includes("handleNav('about')") &&
    navbarSrc.includes('About') &&
    appSrc.includes("case 'about':"),
  'Navbar renders Home and About links for desktop/mobile and App routes #about to AboutPage'
);
assert(
  authCtxSrc.includes('authVerified') &&
    authCtxSrc.includes('verifyingAuth') &&
    authCtxSrc.includes('token && authVerified && isValidRole(user?.role)'),
  'AuthContext requires server verification before treating a persisted token as authenticated'
);
assert(
  appSrc.includes("page === 'role-select'") &&
    appSrc.includes('verifyingAuth') &&
    navbarSrc.includes('{hasRoleAuth && (') &&
    !sidebarSrc.includes('publicLinks'),
  'App.jsx, Navbar.jsx, and Sidebar.jsx block unauthenticated access and navigation to exercises'
);
assert(
  exerciseListSrc.includes('hasVerifiedSession') &&
    exerciseListSrc.includes('Authentication Required') &&
    exerciseListSrc.includes('canStartSession'),
  'ExerciseListPage enforces verified auth guard and scopes Start AI Guidance to patient role'
);

// 9. Scenario 6 & 7: Direct protected exercise URLs & invalid/expired token denial
assert(
  resolveAccessiblePage('exercises', false, 'patient') === 'role-select' &&
    resolveAccessiblePage('session', false, 'patient') === 'login' &&
    resolveAccessiblePage('progress', false, 'patient') === 'login',
  'Scenario 6 & 7: Stale local role without valid authenticated session cannot open exercises, session, or progress'
);
assert(
  resolveAccessiblePage('exercises', true, 'invalid_role') === 'role-select' &&
    resolveAccessiblePage('session', true, '') === 'login' &&
    getAuthorizedExerciseRoute(false, 'admin') === 'role-select' &&
    getAuthorizedExerciseRoute(true, null) === 'role-select',
  'Scenario 7: Missing/invalid server role or unverified token never grants exercise or admin access'
);
assert(
  authCtxSrc.includes('setFailedToken(token)') &&
    authCtxSrc.includes('err?.status === 401 || err?.status === 403') &&
    authCtxSrc.includes('setToken(null)') &&
    authCtxSrc.includes('setUser(null)'),
  'Scenario 7: AuthContext invalidates failed/401/403 tokens and clears stored session state'
);

// 10. Login & Patient Registration UI, Validation, Loading Guard & Password Toggle
const registerSrc = fs.readFileSync(path.resolve(__dirname, '../pages/RegisterPage.jsx'), 'utf8');
const passwordInputSrc = fs.readFileSync(path.resolve(__dirname, '../components/auth/PasswordInput.jsx'), 'utf8');

assert(
  isValidEmail('patient@clinic.org') &&
    !isValidEmail('invalid-email') &&
    validateLoginFields({ email: '', password: 'secret' }) === 'Please enter your email address.' &&
    validateLoginFields({ email: 'bad', password: 'secret' }) === 'Please enter a valid email address.' &&
    validateLoginFields({ email: 'user@clinic.org', password: '' }) === 'Please enter your password.' &&
    validateLoginFields({ email: ' user@clinic.org ', password: 'mypassword' }) === '',
  'validateLoginFields enforces email & password checks cleanly'
);
assert(
  validateRegistrationFields({ fullName: 'A', email: 'p@clinic.org', password: 'password123' }) ===
    'Please enter your full name (at least 2 characters).' &&
    validateRegistrationFields({ fullName: 'Alex Parker', email: 'bad', password: 'password123' }) ===
      'Please enter a valid email address.' &&
    validateRegistrationFields({ fullName: 'Alex Parker', email: 'p@clinic.org', password: 'short' }) ===
      'Password must be at least 8 characters long.' &&
    validateRegistrationFields({
      fullName: 'Alex Parker',
      email: 'p@clinic.org',
      password: 'a'.repeat(73),
    }) === 'Password must be 72 UTF-8 bytes or fewer.' &&
    validateRegistrationFields({
      fullName: 'Alex Parker',
      email: 'p@clinic.org',
      password: 'StrongPassword1!',
    }) === '',
  'validateRegistrationFields enforces name, email, 8-char min, and 72-byte max rules cleanly'
);
assert(
  passwordInputSrc.includes('Show password') &&
    passwordInputSrc.includes('Hide password') &&
    passwordInputSrc.includes("visible ? 'text' : 'password'") &&
    passwordInputSrc.includes('disabled={disabled}'),
  'PasswordInput supports accessible show/hide toggle and respects disabled loading state'
);
assert(
  loginSrc.includes('validateLoginFields') &&
    loginSrc.includes('if (loading) return;') &&
    loginSrc.includes('role="alert"') &&
    loginSrc.includes('Signing In…') &&
    loginSrc.includes('<PasswordInput') &&
    !loginSrc.includes('localStorage.setItem'),
  'LoginPage prevents duplicate submissions while loading, uses PasswordInput, and never stores passwords'
);
assert(
  registerSrc.includes('validateRegistrationFields') &&
    registerSrc.includes('if (loading) return;') &&
    registerSrc.includes('Account Details') &&
    registerSrc.includes('Rehabilitation Preferences (Optional)') &&
    registerSrc.includes('Indicates required fields') &&
    registerSrc.includes('Creating Account…') &&
    registerSrc.includes("await register(formData.fullName.trim(), formData.email.trim(), formData.password,") &&
    registerSrc.includes('registration-pending-confirmation') &&
    registerSrc.includes("onNavigate('login', { role: 'patient' })"),
  'RegisterPage groups fields cleanly, explains required fields, enforces loading guard, and routes Sign In to patient login'
);

// Phase 19: Admin Exercise Management Route & Sidebar Access Control
assert(VALID_PAGES.includes('admin-exercises'), 'VALID_PAGES includes admin-exercises');
assert(canAccessPage('admin-exercises', true, 'admin') === true, 'admin can access admin-exercises');
assert(canAccessPage('admin-exercises', false, null) === false, 'unauthenticated cannot access admin-exercises');
assert(canAccessPage('admin-exercises', true, 'patient') === false, 'patient cannot access admin-exercises');
assert(canAccessPage('admin-exercises', true, 'physiotherapist') === false, 'physiotherapist cannot access admin-exercises');
assert(canAccessPage('admin-exercises', true, 'therapist') === false, 'therapist cannot access admin-exercises');
assert(sidebarSrc.includes("'admin-exercises'") && sidebarSrc.includes("'Exercise Management'"), 'Sidebar.jsx includes Exercise Management under adminLinks');
assert(appSrc.includes("case 'admin-exercises':"), 'App.jsx handles admin-exercises route');

console.log(`\n============================================================`);
console.log(`Step 1 Role & Routing Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

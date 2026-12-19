import React, { useState, useEffect, useCallback } from 'react';
import Navbar from './components/common/Navbar';
import LandingPage from './pages/LandingPage';
import AboutPage from './pages/AboutPage';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import AdminDashboardPage from './pages/AdminDashboardPage';
import PatientDashboard from './pages/PatientDashboard';
import ExerciseListPage from './pages/ExerciseListPage';
import ExerciseSessionPage from './pages/ExerciseSessionPage';
import SessionResultsPage from './pages/SessionResultsPage';
import ProgressPage from './pages/ProgressPage';
import PhysioDashboardPage from './pages/PhysioDashboardPage';
import NotificationsPage from './pages/NotificationsPage';
import PatientAppShell from './components/patient/PatientAppShell';
import ErrorBoundary from './components/common/ErrorBoundary';
import { AuthProvider, useAuth } from './context/AuthContext';
import { NotificationProvider } from './context/NotificationContext';
import {
  PUBLIC_PAGES,
  VALID_PAGES,
  isPatientRole,
  resolveAccessiblePage,
  resolveLoginRoleHint,
} from './utils/roles';

const ACTIVE_SESSION_STORAGE_KEY = 'rehab_active_exercise';
const LOGIN_ROLE_HINT_STORAGE_KEY = 'rehab_login_role_hint';

function readStoredLoginRoleHint() {
  try {
    const raw = window.sessionStorage?.getItem(LOGIN_ROLE_HINT_STORAGE_KEY);
    return resolveLoginRoleHint('login', null, raw || 'patient');
  } catch {
    return 'patient';
  }
}

function persistLoginRoleHint(role) {
  try {
    const safeRole = resolveLoginRoleHint('login', { role }, 'patient');
    window.sessionStorage?.setItem(LOGIN_ROLE_HINT_STORAGE_KEY, safeRole);
  } catch {
    // ignore storage failures
  }
}

function readStoredSessionExercise() {
  try {
    const raw = window.sessionStorage?.getItem(ACTIVE_SESSION_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function persistSessionExercise(payload) {
  try {
    if (payload) {
      window.sessionStorage?.setItem(ACTIVE_SESSION_STORAGE_KEY, JSON.stringify(payload));
    } else {
      window.sessionStorage?.removeItem(ACTIVE_SESSION_STORAGE_KEY);
    }
  } catch {
    // ignore storage failures
  }
}

function getHashPage() {
  const hash = window.location.hash.replace('#', '').trim();
  if (hash && VALID_PAGES.includes(hash)) {
    return hash;
  }
  return 'landing';
}

function AppContent() {
  const { user, isAuthenticated, verifyingAuth } = useAuth();
  const [activePage, setActivePage] = useState(getHashPage);
  // Structured session results passed from ExerciseSessionPage -> SessionResultsPage
  const [sessionResults, setSessionResults] = useState(null);
  // Phase 17 & Phase 7: Selected exercise or prescription preserved across navigation
  const [sessionPrescription, setSessionPrescription] = useState(readStoredSessionExercise);
  const [loginRoleHint, setLoginRoleHint] = useState(readStoredLoginRoleHint);
  const [loginNavVersion, setLoginNavVersion] = useState(0);
  const [roleSelectNotice, setRoleSelectNotice] = useState(null);

  const effectivePage = resolveAccessiblePage(activePage, isAuthenticated, user?.role);
  const derivedRoleSelectNotice =
    roleSelectNotice ||
    (!verifyingAuth && !isAuthenticated && activePage === 'exercises'
      ? 'Sign in required to browse active exercises. Select your role below.'
      : null);

  // Keep URL hash synchronized with derived authorized page once auth verification settles
  useEffect(() => {
    if (verifyingAuth) return;
    const currentHash = window.location.hash.replace('#', '').trim();
    if (currentHash !== effectivePage) {
      window.location.hash = effectivePage;
    }
  }, [effectivePage, verifyingAuth]);

  // Sync state to URL hash; optionally accept a results or prescription payload
  const navigateTo = useCallback(
    (page, payload = null) => {
      if (!isAuthenticated && (page === 'role-select' || page === 'exercises')) {
        const notice =
          page === 'exercises' || payload?.reason === 'exercises'
            ? 'Sign in required to browse active exercises. Select your role below.'
            : 'Choose your role below to sign in to your workspace.';
        setRoleSelectNotice(notice);
        setActivePage('role-select');
        if (window.location.hash.replace('#', '').trim() !== 'role-select') {
          window.location.hash = 'role-select';
        }
        window.scrollTo({ top: 0, behavior: 'smooth' });
        return;
      }

      const targetPage = resolveAccessiblePage(page, isAuthenticated, user?.role);
      setRoleSelectNotice(null);

      if (targetPage === 'login') {
        const nextHint = resolveLoginRoleHint(page, payload, 'patient');
        setLoginRoleHint(nextHint);
        persistLoginRoleHint(nextHint);
        setLoginNavVersion((v) => v + 1);
      }
      if (targetPage === 'session-results' && payload) {
        setSessionResults(payload);
      }
      // Preserve selected exercise or prescription when starting or repeating a session
      if (targetPage === 'session' && payload) {
        if (payload.clearSelection) {
          setSessionPrescription(null);
          persistSessionExercise(null);
        } else if (payload.exercise_slug || payload.exercise_id) {
          setSessionPrescription(payload);
          persistSessionExercise(payload);
        }
      }

      setActivePage(targetPage);
      if (window.location.hash.replace('#', '').trim() !== targetPage) {
        window.location.hash = targetPage;
      }
      window.scrollTo({ top: 0, behavior: 'smooth' });
    },
    [isAuthenticated, user?.role]
  );

  // Listen for browser back/forward and enforce access protection on hash changes
  useEffect(() => {
    const handleHashChange = () => {
      const requested = getHashPage();
      if (verifyingAuth) {
        setActivePage(requested);
        return;
      }
      const authorized = resolveAccessiblePage(requested, isAuthenticated, user?.role);
      if (!isAuthenticated && requested === 'exercises') {
        setRoleSelectNotice('Sign in required to browse active exercises. Select your role below.');
      } else {
        setRoleSelectNotice(null);
      }
      if (authorized === 'login') {
        const nextHint = resolveLoginRoleHint(requested, null, readStoredLoginRoleHint());
        setLoginRoleHint(nextHint);
        persistLoginRoleHint(nextHint);
      }
      setActivePage(authorized);
      if (authorized !== requested) {
        window.location.hash = authorized;
      }
    };

    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, [isAuthenticated, user?.role, verifyingAuth]);

  const renderCurrentPage = () => {
    if (verifyingAuth && !PUBLIC_PAGES.includes(activePage)) {
      return (
        <div
          style={{
            minHeight: '60vh',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: 'var(--text-muted)',
            fontWeight: 500,
          }}
        >
          Verifying authenticated session…
        </div>
      );
    }

    switch (effectivePage) {
      case 'landing':
        return <LandingPage onNavigate={navigateTo} roleSelectNotice={derivedRoleSelectNotice} />;
      case 'about':
        return <AboutPage onNavigate={navigateTo} />;
      case 'role-select':
        return <LandingPage onNavigate={navigateTo} roleSelectNotice={derivedRoleSelectNotice} roleSelectOnly />;
      case 'login':
        return (
          <LoginPage
            key={`${loginRoleHint}-${loginNavVersion}`}
            onNavigate={navigateTo}
            initialRole={loginRoleHint}
          />
        );
      case 'register':
        return <RegisterPage onNavigate={navigateTo} />;
      case 'admin-dashboard':
        return <AdminDashboardPage key="admin-dashboard" onNavigate={navigateTo} initialTab="overview" />;
      case 'admin-exercises':
        return <AdminDashboardPage key="admin-exercises" onNavigate={navigateTo} initialTab="exercises" />;
      case 'admin-appointments':
        return <AdminDashboardPage key="admin-appointments" onNavigate={navigateTo} initialTab="appointments" />;
      case 'admin-billing':
        return <AdminDashboardPage key="admin-billing" onNavigate={navigateTo} initialTab="billing" />;
      case 'admin-clinic-settings':
        return <AdminDashboardPage key="admin-clinic-settings" onNavigate={navigateTo} initialTab="clinic" />;
      case 'admin-reports':
        return <AdminDashboardPage key="admin-reports" onNavigate={navigateTo} initialTab="reports" />;
      case 'patient-dashboard':
        return <PatientDashboard key="patient-dashboard" onNavigate={navigateTo} initialTab="overview" />;
      case 'patient-appointments':
        return <PatientDashboard key="patient-appointments" onNavigate={navigateTo} initialTab="appointments" />;
      case 'patient-billing':
        return <PatientDashboard key="patient-billing" onNavigate={navigateTo} initialTab="billing" />;
      case 'exercises':
        return <ExerciseListPage onNavigate={navigateTo} />;
      case 'session':
        return <ExerciseSessionPage onNavigate={navigateTo} prescription={sessionPrescription} />;
      case 'session-results':
        return (
          <SessionResultsPage
            results={sessionResults}
            onNavigate={navigateTo}
            onRestart={() => {
              setSessionResults(null);
              navigateTo('session', sessionPrescription);
            }}
          />
        );
      case 'progress':
        return <ProgressPage onNavigate={navigateTo} />;
      case 'physio-dashboard':
        return <PhysioDashboardPage key="physio-dashboard" onNavigate={navigateTo} initialTab="roster" />;
      case 'physio-appointments':
        return <PhysioDashboardPage key="physio-appointments" onNavigate={navigateTo} initialTab="appointments" />;
      case 'physio-reports':
        return <PhysioDashboardPage key="physio-reports" onNavigate={navigateTo} initialTab="reports" />;
      case 'notifications':
        return <NotificationsPage onNavigate={navigateTo} />;
      default:
        return <LandingPage onNavigate={navigateTo} />;
    }
  };

  const isPatientAppMode = Boolean(
    isAuthenticated && isPatientRole(user?.role) && !PUBLIC_PAGES.includes(effectivePage)
  );

  const handleRecoveryHome = useCallback(() => {
    persistSessionExercise(null);
    setSessionPrescription(null);
    const safeTarget = isAuthenticated
      ? isPatientRole(user?.role)
        ? 'patient-dashboard'
        : resolveAccessiblePage('landing', isAuthenticated, user?.role)
      : 'landing';
    navigateTo(safeTarget);
  }, [isAuthenticated, navigateTo, user?.role]);

  if (isPatientAppMode) {
    return (
      <PatientAppShell activePage={effectivePage} onNavigate={navigateTo}>
        <ErrorBoundary
          key={effectivePage}
          title="Unable to Open Exercise or Patient View"
          fallbackLabel="Back to Patient Home"
          onFallbackNavigate={() => {
            persistSessionExercise(null);
            setSessionPrescription(null);
            navigateTo('patient-dashboard');
          }}
        >
          {renderCurrentPage()}
        </ErrorBoundary>
      </PatientAppShell>
    );
  }

  return (
    <div className="app-root">
      {/* Main Top Navigation */}
      <Navbar activePage={effectivePage} onNavigate={navigateTo} />

      {/* Dynamic Main View protected by ErrorBoundary */}
      <ErrorBoundary
        key={effectivePage}
        fallbackLabel="Back to Home"
        onFallbackNavigate={handleRecoveryHome}
      >
        {renderCurrentPage()}
      </ErrorBoundary>
    </div>
  );
}

function App() {
  return (
    <ErrorBoundary title="Application Startup Recovery" fallbackLabel="Reload Application">
      <AuthProvider>
        <NotificationProvider>
          <AppContent />
        </NotificationProvider>
      </AuthProvider>
    </ErrorBoundary>
  );
}

export default App;

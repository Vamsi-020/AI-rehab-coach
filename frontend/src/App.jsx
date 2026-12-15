import React, { useState, useEffect, useCallback } from 'react';
import Navbar from './components/common/Navbar';
import LandingPage from './pages/LandingPage';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import AdminDashboardPage from './pages/AdminDashboardPage';
import PatientDashboard from './pages/PatientDashboard';
import ExerciseListPage from './pages/ExerciseListPage';
import ExerciseSessionPage from './pages/ExerciseSessionPage';
import SessionResultsPage from './pages/SessionResultsPage';
import ProgressPage from './pages/ProgressPage';
import PhysioDashboardPage from './pages/PhysioDashboardPage';
import { AuthProvider, useAuth } from './context/AuthContext';
import { VALID_PAGES, resolveAccessiblePage } from './utils/roles';

function getHashPage() {
  const hash = window.location.hash.replace('#', '').trim();
  if (hash && VALID_PAGES.includes(hash)) {
    return hash;
  }
  return 'landing';
}

function AppContent() {
  const { user, isAuthenticated } = useAuth();
  const [activePage, setActivePage] = useState(getHashPage);
  // Structured session results passed from ExerciseSessionPage -> SessionResultsPage
  const [sessionResults, setSessionResults] = useState(null);
  // Phase 17: Prescription payload passed from PatientDashboard -> ExerciseSessionPage
  const [sessionPrescription, setSessionPrescription] = useState(null);

  const effectivePage = resolveAccessiblePage(activePage, isAuthenticated, user?.role);

  // Keep URL hash synchronized with derived authorized page
  useEffect(() => {
    const currentHash = window.location.hash.replace('#', '').trim();
    if (currentHash !== effectivePage) {
      window.location.hash = effectivePage;
    }
  }, [effectivePage]);

  // Sync state to URL hash; optionally accept a results or prescription payload
  const navigateTo = useCallback(
    (page, payload = null) => {
      const targetPage = resolveAccessiblePage(page, isAuthenticated, user?.role);

      if (targetPage === 'session-results' && payload) {
        setSessionResults(payload);
      }
      // Phase 17: When navigating to session from prescription, store prescription config
      if (targetPage === 'session' && payload && payload.exercise_slug) {
        setSessionPrescription(payload);
      } else if (targetPage === 'session' && !payload) {
        // Clear prescription when starting a free (non-prescribed) session
        setSessionPrescription(null);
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
      const authorized = resolveAccessiblePage(requested, isAuthenticated, user?.role);
      setActivePage(authorized);
      if (authorized !== requested) {
        window.location.hash = authorized;
      }
    };

    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, [isAuthenticated, user?.role]);

  const renderCurrentPage = () => {
    switch (effectivePage) {
      case 'landing':
        return <LandingPage onNavigate={navigateTo} />;
      case 'login':
        return <LoginPage onNavigate={navigateTo} />;
      case 'register':
        return <RegisterPage onNavigate={navigateTo} />;
      case 'admin-dashboard':
        return <AdminDashboardPage onNavigate={navigateTo} />;
      case 'patient-dashboard':
        return <PatientDashboard onNavigate={navigateTo} />;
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
              navigateTo('session');
            }}
          />
        );
      case 'progress':
        return <ProgressPage onNavigate={navigateTo} />;
      case 'physio-dashboard':
        return <PhysioDashboardPage onNavigate={navigateTo} />;
      default:
        return <LandingPage onNavigate={navigateTo} />;
    }
  };

  return (
    <div className="app-root">
      {/* Development-only Quick Navigator Bar (excluded from production builds) */}
      {import.meta.env.DEV && (
        <div className="demo-quickbar">
          <div className="demo-quickbar-left">
            <span className="demo-quickbar-tag">Dev Mode</span>
            <span>Switch Page View:</span>
          </div>
          <div className="demo-quickbar-buttons">
            <button
              className={`demo-quick-btn ${effectivePage === 'landing' ? 'active' : ''}`}
              onClick={() => navigateTo('landing')}
            >
              1. Landing
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'login' ? 'active' : ''}`}
              onClick={() => navigateTo('login')}
            >
              2. Login
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'register' ? 'active' : ''}`}
              onClick={() => navigateTo('register')}
            >
              3. Register
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'patient-dashboard' ? 'active' : ''}`}
              onClick={() => navigateTo('patient-dashboard')}
            >
              4. Patient Dashboard
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'exercises' ? 'active' : ''}`}
              onClick={() => navigateTo('exercises')}
            >
              5. Exercise Page
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'session' ? 'active' : ''}`}
              onClick={() => navigateTo('session')}
            >
              6. Exercise Session
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'session-results' ? 'active' : ''}`}
              onClick={() => navigateTo('session-results')}
            >
              7. Session Results
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'progress' ? 'active' : ''}`}
              onClick={() => navigateTo('progress')}
            >
              8. Progress Page
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'physio-dashboard' ? 'active' : ''}`}
              onClick={() => navigateTo('physio-dashboard')}
            >
              9. Physio Dashboard
            </button>
            <button
              className={`demo-quick-btn ${effectivePage === 'admin-dashboard' ? 'active' : ''}`}
              onClick={() => navigateTo('admin-dashboard')}
            >
              10. Admin Dashboard
            </button>
          </div>
        </div>
      )}

      {/* Main Top Navigation */}
      <Navbar activePage={effectivePage} onNavigate={navigateTo} />

      {/* Dynamic Main View */}
      {renderCurrentPage()}
    </div>
  );
}

function App() {
  return (
    <AuthProvider>
      <AppContent />
    </AuthProvider>
  );
}

export default App;

import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIcon,
  BarChartIcon,
  BellIcon,
  CalendarIcon,
  CloseIcon,
  CreditCardIcon,
  DumbbellIcon,
  HeartPulseIcon,
  LogOutIcon,
  MenuIcon,
  PlayIcon,
  RefreshIcon,
} from '../common/Icons';
import { useAuth } from '../../context/AuthContext';
import { useNotifications } from '../../context/NotificationContext';
import {
  getPendingOfflineSessionsCount,
  syncOfflineSessions,
} from '../../services/sessionController';

const BOTTOM_NAV_ITEMS = [
  { id: 'patient-dashboard', label: 'Home', icon: ActivityIcon },
  { id: 'exercises', label: 'Exercises', icon: DumbbellIcon },
  { id: 'session', label: 'AI Coach', icon: PlayIcon, isCoach: true },
  { id: 'progress', label: 'Progress', icon: BarChartIcon },
];

const PatientAppShell = ({ activePage, onNavigate, children }) => {
  const { user, isAuthenticated, logout } = useAuth();
  const { unreadCount } = useNotifications();
  const [isOnline, setIsOnline] = useState(
    typeof navigator !== 'undefined' ? navigator.onLine !== false : true
  );
  const [pendingSyncCount, setPendingSyncCount] = useState(getPendingOfflineSessionsCount);
  const [syncingOffline, setSyncingOffline] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);

  const hideBottomNav = activePage === 'session';

  const refreshQueueCount = useCallback(() => {
    setPendingSyncCount(getPendingOfflineSessionsCount());
  }, []);

  const handleManualSync = useCallback(async () => {
    if (!isAuthenticated || !isOnline || syncingOffline) return;
    setSyncingOffline(true);
    try {
      await syncOfflineSessions({ isAuthenticated });
    } finally {
      refreshQueueCount();
      setSyncingOffline(false);
    }
  }, [isAuthenticated, isOnline, syncingOffline, refreshQueueCount]);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const onOnline = () => {
      setIsOnline(true);
      handleManualSync();
    };
    const onOffline = () => {
      setIsOnline(false);
      refreshQueueCount();
    };
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    window.addEventListener('storage', refreshQueueCount);
    window.addEventListener('rehab:offline-queue-changed', refreshQueueCount);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
      window.removeEventListener('storage', refreshQueueCount);
      window.removeEventListener('rehab:offline-queue-changed', refreshQueueCount);
    };
  }, [handleManualSync, refreshQueueCount]);

  useEffect(() => {
    refreshQueueCount();
  }, [activePage, refreshQueueCount]);

  const firstName = user?.full_name ? user.full_name.split(' ')[0] : 'Patient';
  const isCareHubActive =
    activePage === 'patient-appointments' ||
    activePage === 'patient-billing' ||
    activePage === 'notifications';

  const handleNav = (page) => {
    setMoreOpen(false);
    onNavigate(page);
  };

  const handleLogout = () => {
    setMoreOpen(false);
    logout();
    onNavigate('login', { role: 'patient' });
  };

  return (
    <div
      className={`patient-app-mode ${hideBottomNav ? '' : 'has-bottom-nav'}`}
      data-testid="patient-app-shell"
    >
      {/* Dedicated Mobile-First Patient App Header */}
      <header className="patient-app-header" aria-label="Patient App Header">
        <div className="patient-app-header-inner">
          <button
            type="button"
            className="patient-app-brand"
            onClick={() => handleNav('patient-dashboard')}
            aria-label="Go to Patient App Home"
          >
            <span className="patient-app-brand-mark">
              <HeartPulseIcon size={19} />
            </span>
            <span>
              <span className="patient-app-brand-title" style={{ display: 'block' }}>
                My Rehab App
              </span>
              <span className="patient-app-brand-sub" style={{ display: 'block' }}>
                {firstName} • {isOnline ? 'Connected' : 'Offline'}
              </span>
            </span>
          </button>

          <div className="patient-app-header-actions">
            <button
              id="patient-header-appointments-btn"
              type="button"
              className="patient-icon-btn"
              onClick={() => handleNav('patient-appointments')}
              aria-label="My Appointments"
              title="Appointments"
            >
              <CalendarIcon size={17} />
              <span className="patient-logout-label">Visits</span>
            </button>

            <button
              id="patient-header-notifications-btn"
              type="button"
              className="patient-icon-btn"
              onClick={() => handleNav('notifications')}
              aria-label={`Notifications${unreadCount > 0 ? ` (${unreadCount} unread)` : ''}`}
              title="Notifications"
            >
              <BellIcon size={18} />
              {unreadCount > 0 && (
                <span className="patient-bell-count" data-testid="patient-header-unread-badge">
                  {unreadCount > 9 ? '9+' : unreadCount}
                </span>
              )}
            </button>

            <button
              id="patient-header-logout-btn"
              type="button"
              className="patient-icon-btn"
              onClick={handleLogout}
              aria-label="Sign Out"
              title="Sign Out"
            >
              <LogOutIcon size={17} />
              <span className="patient-logout-label">Sign Out</span>
            </button>
          </div>
        </div>
      </header>

      {/* Offline / Pending Sync Banner */}
      {(!isOnline || pendingSyncCount > 0) && (
        <div className="patient-offline-banner" role="status" data-testid="patient-offline-banner">
          {!isOnline ? (
            <span>
              You are offline. Completed workouts are saved locally and will sync automatically when online.
            </span>
          ) : (
            <span>
              {pendingSyncCount} offline session{pendingSyncCount === 1 ? '' : 's'} queued for sync.
            </span>
          )}
          {isOnline && pendingSyncCount > 0 && (
            <button
              type="button"
              className="patient-sync-pill"
              onClick={handleManualSync}
              disabled={syncingOffline}
            >
              <RefreshIcon size={12} style={{ marginRight: 4, verticalAlign: 'middle' }} />
              {syncingOffline ? 'Syncing…' : 'Sync Now'}
            </button>
          )}
        </div>
      )}

      {/* Main Patient App View */}
      <div className="patient-app-body">{children}</div>

      {/* Mobile Bottom Navigation Bar */}
      {!hideBottomNav && (
        <nav
          className="patient-bottom-nav"
          aria-label="Patient App Bottom Navigation"
          data-testid="patient-bottom-nav"
        >
          {BOTTOM_NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive =
              activePage === item.id ||
              (item.id === 'session' && activePage === 'session-results');
            return (
              <button
                key={item.id}
                type="button"
                className={`patient-bottom-nav-btn ${isActive ? 'active' : ''} ${
                  item.isCoach ? 'coach-cta' : ''
                }`}
                onClick={() => handleNav(item.id)}
                aria-current={isActive ? 'page' : undefined}
              >
                <Icon size={20} />
                <span>{item.label}</span>
              </button>
            );
          })}

          <button
            type="button"
            className={`patient-bottom-nav-btn ${isCareHubActive || moreOpen ? 'active' : ''}`}
            onClick={() => setMoreOpen((prev) => !prev)}
            aria-expanded={moreOpen}
            aria-label="More Care Hub Options"
          >
            <MenuIcon size={20} />
            <span>More</span>
            {unreadCount > 0 && (
              <span className="patient-bottom-nav-dot">
                {unreadCount > 9 ? '9+' : unreadCount}
              </span>
            )}
          </button>
        </nav>
      )}

      {/* Mobile More Drawer (Appointments, Billing, Notifications, Sign Out) */}
      {moreOpen && (
        <div
          className="patient-more-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Care Hub Navigation"
          onClick={() => setMoreOpen(false)}
        >
          <div className="patient-more-sheet" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: '0.98rem', color: 'var(--text-main)' }}>
                  Care Hub &amp; Account
                </div>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                  {user?.full_name || 'Patient Account'}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setMoreOpen(false)}
                aria-label="Close Care Hub menu"
                style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 6 }}
              >
                <CloseIcon size={18} />
              </button>
            </div>

            <button
              type="button"
              className={`patient-more-item ${activePage === 'patient-appointments' ? 'active' : ''}`}
              onClick={() => handleNav('patient-appointments')}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                <CalendarIcon size={18} />
                My Appointments
              </span>
              <span>→</span>
            </button>

            <button
              type="button"
              className={`patient-more-item ${activePage === 'patient-billing' ? 'active' : ''}`}
              onClick={() => handleNav('patient-billing')}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                <CreditCardIcon size={18} />
                Billing &amp; Payments
              </span>
              <span>→</span>
            </button>

            <button
              type="button"
              className={`patient-more-item ${activePage === 'notifications' ? 'active' : ''}`}
              onClick={() => handleNav('notifications')}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                <BellIcon size={18} />
                Notifications &amp; Preferences
              </span>
              <span className="badge badge-primary">
                {unreadCount > 0 ? `${unreadCount} unread` : 'Open'}
              </span>
            </button>

            <button
              type="button"
              className="patient-more-item"
              style={{ color: '#b91c1c', borderColor: '#fecaca', background: '#fef2f2' }}
              onClick={handleLogout}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                <LogOutIcon size={18} />
                Sign Out
              </span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default PatientAppShell;

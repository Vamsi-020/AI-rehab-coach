import React, { useState, useEffect, useRef } from 'react';
import { HeartPulseIcon, MenuIcon, CloseIcon, UserIcon, LogOutIcon, BellIcon } from './Icons';
import Button from './Button';
import { useAuth } from '../../context/AuthContext';
import {
  formatRelativeTime,
  getNotificationBadgeMeta,
  useNotifications,
} from '../../context/NotificationContext';
import {
  canAccessPage,
  getDefaultDashboardPage,
  isAdminRole,
  isPatientRole,
  isPhysioRole,
  isValidRole,
} from '../../utils/roles';

// ─── NotificationPopover ──────────────────────────────────────────────────────

const NotificationPopover = ({
  notifications,
  unreadCount,
  loading,
  error,
  onMarkRead,
  onMarkAllRead,
  onOpenCenter,
  onActionNavigate,
  onClose,
}) => {
  const [filterMode, setFilterMode] = useState('all');
  const [markingAll, setMarkingAll] = useState(false);

  const visibleItems = filterMode === 'unread'
    ? notifications.filter((n) => !n.is_read)
    : notifications;

  const handleMarkAll = async () => {
    setMarkingAll(true);
    try {
      await onMarkAllRead();
    } finally {
      setMarkingAll(false);
    }
  };

  return (
    <div
      id="notification-popover"
      role="dialog"
      aria-label="Notifications"
      style={{
        position: 'absolute',
        top: 'calc(100% + 10px)',
        right: 0,
        width: 'min(390px, calc(100vw - 24px))',
        maxHeight: 500,
        display: 'flex',
        flexDirection: 'column',
        background: 'var(--bg-card, #fff)',
        border: '1px solid var(--border-subtle, #e5e7eb)',
        borderRadius: 'var(--radius-lg, 12px)',
        boxShadow: '0 12px 40px rgba(0,0,0,0.14)',
        zIndex: 1000,
        fontFamily: 'inherit',
        overflow: 'hidden',
      }}
    >
      {/* Popover header */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '12px 16px',
        borderBottom: '1px solid var(--border-subtle, #e5e7eb)',
        background: 'var(--bg-card, #fff)',
        gap: 8,
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
          <span style={{ fontWeight: 700, fontSize: '0.95rem', color: 'var(--text-main)' }}>
            Notifications
          </span>
          {unreadCount > 0 && (
            <span style={{
              fontSize: '0.72rem',
              fontWeight: 700,
              background: 'var(--primary-600, #2563eb)',
              color: '#fff',
              borderRadius: 999,
              padding: '1px 7px',
            }}>
              {unreadCount} new
            </span>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {unreadCount > 0 && (
            <button
              id="popover-mark-all-read-btn"
              type="button"
              onClick={handleMarkAll}
              disabled={markingAll}
              style={{
                background: 'none',
                border: 'none',
                color: 'var(--primary-600, #2563eb)',
                fontSize: '0.74rem',
                fontWeight: 700,
                cursor: markingAll ? 'wait' : 'pointer',
                padding: '2px 4px',
                fontFamily: 'inherit',
              }}
            >
              {markingAll ? 'Updating…' : 'Mark all read'}
            </button>
          )}
          <button
            onClick={onClose}
            aria-label="Close notifications"
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)', padding: 4, borderRadius: 6 }}
          >
            <CloseIcon size={16} />
          </button>
        </div>
      </div>

      {/* Quick All / Unread tabs */}
      <div style={{
        display: 'flex',
        gap: 6,
        padding: '8px 16px',
        borderBottom: '1px solid var(--border-subtle, #f1f5f9)',
        background: 'var(--bg-subtle, #f8fafc)',
      }}>
        {['all', 'unread'].map((mode) => (
          <button
            key={mode}
            type="button"
            onClick={() => setFilterMode(mode)}
            style={{
              border: 'none',
              borderRadius: 999,
              padding: '3px 10px',
              fontSize: '0.74rem',
              fontWeight: 600,
              cursor: 'pointer',
              fontFamily: 'inherit',
              background: filterMode === mode ? 'var(--primary-600, #2563eb)' : '#fff',
              color: filterMode === mode ? '#fff' : 'var(--text-muted)',
              boxShadow: filterMode === mode ? 'none' : 'inset 0 0 0 1px var(--border-subtle, #e2e8f0)',
            }}
          >
            {mode === 'all' ? `All (${notifications.length})` : `Unread (${unreadCount})`}
          </button>
        ))}
      </div>

      {/* Body */}
      <div style={{ padding: '4px 0', overflowY: 'auto', flex: 1 }}>
        {loading && (
          <div style={{ padding: '28px 18px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
            Loading notifications…
          </div>
        )}

        {!loading && error && (
          <div style={{ padding: '28px 18px', textAlign: 'center', color: 'var(--error-600, #dc2626)', fontSize: '0.875rem' }}>
            Unable to load notifications.
          </div>
        )}

        {!loading && !error && visibleItems.length === 0 && (
          <div style={{ padding: '32px 18px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
            <BellIcon size={28} style={{ opacity: 0.3, marginBottom: 8 }} />
            <p style={{ margin: '8px 0 0' }}>
              {filterMode === 'unread' ? 'No unread notifications.' : "You're all caught up!"}
            </p>
          </div>
        )}

        {!loading && !error && visibleItems.slice(0, 15).map((n) => {
          const badge = getNotificationBadgeMeta(n);
          return (
            <div
              key={n.id}
              id={`notification-item-${n.id}`}
              style={{
                display: 'flex',
                gap: 10,
                padding: '11px 16px',
                background: n.is_read ? 'transparent' : 'var(--primary-50, #eff6ff)',
                borderLeft: n.is_read ? '3px solid transparent' : '3px solid var(--primary-400, #60a5fa)',
                borderBottom: '1px solid var(--border-subtle, #f1f5f9)',
                transition: 'background 0.15s',
              }}
            >
              <div style={{ flexShrink: 0, paddingTop: 2 }}>
                <span style={{
                  fontSize: '0.67rem',
                  fontWeight: 700,
                  background: badge.bg,
                  color: badge.color,
                  borderRadius: 999,
                  padding: '2px 7px',
                  whiteSpace: 'nowrap',
                }}>
                  {badge.label}
                </span>
              </div>

              <div style={{ flex: 1, minWidth: 0 }}>
                <p style={{ margin: '0 0 2px', fontSize: '0.85rem', fontWeight: n.is_read ? 500 : 700, color: 'var(--text-main)', lineHeight: 1.38 }}>
                  {n.title}
                </p>
                <p style={{ margin: '0 0 6px', fontSize: '0.78rem', color: 'var(--text-muted)', lineHeight: 1.42 }}>
                  {n.message}
                </p>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <span style={{ fontSize: '0.71rem', color: 'var(--text-muted)' }}>
                    {formatRelativeTime(n.created_at)}
                  </span>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    {n.action_url && (
                      <button
                        type="button"
                        onClick={() => onActionNavigate(n)}
                        style={{
                          background: 'none',
                          border: 'none',
                          fontSize: '0.72rem',
                          color: 'var(--text-main)',
                          cursor: 'pointer',
                          padding: 0,
                          fontWeight: 600,
                          fontFamily: 'inherit',
                        }}
                      >
                        Open →
                      </button>
                    )}
                    {!n.is_read && (
                      <button
                        id={`mark-read-btn-${n.id}`}
                        onClick={() => onMarkRead(n.id)}
                        style={{
                          background: 'none',
                          border: 'none',
                          fontSize: '0.73rem',
                          color: 'var(--primary-600, #2563eb)',
                          cursor: 'pointer',
                          padding: 0,
                          fontWeight: 600,
                          fontFamily: 'inherit',
                        }}
                      >
                        Mark as read
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Footer link to full Notification Center */}
      <div style={{
        padding: '10px 16px',
        borderTop: '1px solid var(--border-subtle, #e5e7eb)',
        background: 'var(--bg-card, #fff)',
        textAlign: 'center',
      }}>
        <button
          id="open-notification-center-btn"
          type="button"
          onClick={onOpenCenter}
          style={{
            background: 'none',
            border: 'none',
            color: 'var(--primary-600, #2563eb)',
            fontSize: '0.82rem',
            fontWeight: 700,
            cursor: 'pointer',
            fontFamily: 'inherit',
          }}
        >
          Open Notification Center &amp; Preferences →
        </button>
      </div>
    </div>
  );
};

// ─── Main Navbar ──────────────────────────────────────────────────────────────

const Navbar = ({ activePage, onNavigate }) => {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const { user, isAuthenticated, logout } = useAuth();

  // Notification state (shared across Navbar & NotificationsPage with background polling)
  const {
    notifications,
    unreadCount,
    loading: notifLoading,
    error: notifError,
    refreshNotifications,
    markAsRead,
    markAllAsRead,
  } = useNotifications();
  const [popoverOpen, setPopoverOpen] = useState(false);
  const popoverRef = useRef(null);
  const bellRef = useRef(null);

  // Close popover when clicking outside
  useEffect(() => {
    if (!popoverOpen) return;
    const handler = (e) => {
      if (
        popoverRef.current && !popoverRef.current.contains(e.target) &&
        bellRef.current && !bellRef.current.contains(e.target)
      ) {
        setPopoverOpen(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [popoverOpen]);

  const handleMarkRead = async (notifId) => {
    try {
      await markAsRead(notifId);
    } catch {
      // Silently ignore — notification stays unread
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await markAllAsRead();
    } catch {
      // Silently ignore
    }
  };

  const handleNotificationActionNavigate = async (notif) => {
    if (!notif?.is_read) {
      await handleMarkRead(notif.id);
    }
    const target = String(notif?.action_url || '').replace(/^#/, '').trim();
    setPopoverOpen(false);
    if (target && canAccessPage(target, isAuthenticated, user?.role)) {
      onNavigate(target);
    } else {
      onNavigate('notifications');
    }
  };

  const handleNav = (page, payload = null) => {
    onNavigate(page, payload);
    setMobileMenuOpen(false);
  };

  const handleLogout = () => {
    logout();
    onNavigate('login');
  };

  const hasRoleAuth = Boolean(isAuthenticated && isValidRole(user?.role));
  const isAdmin = hasRoleAuth && isAdminRole(user?.role);
  const isPhysio = hasRoleAuth && isPhysioRole(user?.role);
  const isPatient = hasRoleAuth && isPatientRole(user?.role);

  return (
    <header className="navbar">
      <div className="navbar-container">
        {/* Brand */}
        <div className="navbar-brand" onClick={() => handleNav('landing')}>
          <div className="brand-icon-wrapper">
            <HeartPulseIcon size={22} />
          </div>
          <div className="brand-text">
            <div className="brand-title">AI Rehab Coach</div>
            <div className="brand-subtitle">Smart Physical Therapy</div>
          </div>
        </div>

        {/* Desktop Nav Links */}
        <nav className={`navbar-links ${mobileMenuOpen ? 'open' : ''}`}>
          <button
            className={`nav-link ${activePage === 'landing' ? 'active' : ''}`}
            onClick={() => handleNav('landing')}
          >
            Home
          </button>
          <button
            className={`nav-link ${activePage === 'about' ? 'active' : ''}`}
            onClick={() => handleNav('about')}
          >
            About
          </button>
          {isPatient && (
            <button
              className={`nav-link ${activePage === 'patient-dashboard' ? 'active' : ''}`}
              onClick={() => handleNav('patient-dashboard')}
            >
              Patient Portal
            </button>
          )}
          {hasRoleAuth && (
            <button
              className={`nav-link ${activePage === 'exercises' || activePage === 'session' ? 'active' : ''}`}
              onClick={() => handleNav('exercises')}
            >
              Exercises &amp; AI
            </button>
          )}
          {(isPatient || isPhysio) && (
            <button
              className={`nav-link ${activePage === 'progress' ? 'active' : ''}`}
              onClick={() => handleNav('progress')}
            >
              Progress
            </button>
          )}
          {isPhysio && (
            <button
              className={`nav-link ${activePage === 'physio-dashboard' ? 'active' : ''}`}
              onClick={() => handleNav('physio-dashboard')}
            >
              Physiotherapist
            </button>
          )}
          {isAdmin && (
            <button
              className={`nav-link ${activePage === 'admin-dashboard' ? 'active' : ''}`}
              onClick={() => handleNav('admin-dashboard')}
            >
              Admin Portal
            </button>
          )}
        </nav>

        {/* Right CTA / Auth buttons */}
        <div className="navbar-right">
          {isAuthenticated ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>

              {/* ── Notification Bell ─────────────────────────── */}
              <div style={{ position: 'relative' }}>
                <button
                  id="notification-bell-btn"
                  ref={bellRef}
                  onClick={() => {
                    setPopoverOpen((prev) => {
                      if (!prev) refreshNotifications({ silent: false });
                      return !prev;
                    });
                  }}
                  aria-label={`Notifications${unreadCount > 0 ? ` (${unreadCount} unread)` : ''}`}
                  aria-expanded={popoverOpen}
                  aria-haspopup="dialog"
                  style={{
                    position: 'relative',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    width: 36,
                    height: 36,
                    borderRadius: 'var(--radius-md)',
                    border: popoverOpen
                      ? '1px solid var(--primary-300, #93c5fd)'
                      : '1px solid var(--border-subtle, #e5e7eb)',
                    background: popoverOpen
                      ? 'var(--primary-50, #eff6ff)'
                      : 'transparent',
                    color: popoverOpen ? 'var(--primary-600, #2563eb)' : 'var(--text-muted)',
                    cursor: 'pointer',
                    transition: 'all 0.15s',
                  }}
                >
                  <BellIcon size={17} />
                  {unreadCount > 0 && (
                    <span
                      id="notification-badge"
                      aria-live="polite"
                      style={{
                        position: 'absolute',
                        top: -4,
                        right: -4,
                        minWidth: 17,
                        height: 17,
                        borderRadius: 999,
                        background: 'var(--primary-600, #2563eb)',
                        color: '#fff',
                        fontSize: '0.67rem',
                        fontWeight: 800,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        border: '2px solid var(--bg-main, #fff)',
                        paddingInline: 2,
                      }}
                    >
                      {unreadCount > 9 ? '9+' : unreadCount}
                    </span>
                  )}
                </button>

                {/* Notification Popover */}
                {popoverOpen && (
                  <div ref={popoverRef}>
                    <NotificationPopover
                      notifications={notifications}
                      unreadCount={unreadCount}
                      loading={notifLoading}
                      error={Boolean(notifError)}
                      onMarkRead={handleMarkRead}
                      onMarkAllRead={handleMarkAllRead}
                      onActionNavigate={handleNotificationActionNavigate}
                      onOpenCenter={() => {
                        setPopoverOpen(false);
                        handleNav('notifications');
                      }}
                      onClose={() => setPopoverOpen(false)}
                    />
                  </div>
                )}
              </div>

              {/* ── User account button ───────────────────────── */}
              <button
                className="nav-link"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  fontWeight: 600,
                  fontSize: '0.88rem',
                  padding: '6px 12px',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--primary-50)',
                  color: 'var(--primary-700)',
                  border: '1px solid var(--primary-200)',
                }}
                onClick={() => handleNav(getDefaultDashboardPage(user?.role))}
                title={`Logged in as ${user?.email}`}
              >
                <UserIcon size={16} />
                <span>{user?.full_name?.split(' ')[0] || 'My Account'}</span>
              </button>
              <Button
                variant="ghost"
                size="sm"
                onClick={handleLogout}
                icon={LogOutIcon}
                title="Log out"
              >
                Logout
              </Button>
            </div>
          ) : (
            <div className="navbar-auth-actions">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => handleNav('role-select', { reason: 'signin' })}
                className={`navbar-signin-btn ${activePage === 'login' ? 'active' : ''}`}
              >
                Sign In
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => handleNav('register')}
                icon={UserIcon}
                className="navbar-getstarted-btn"
              >
                Get Started
              </Button>
            </div>
          )}

          {/* Mobile hamburger */}
          <button
            className="mobile-menu-btn"
            onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
            aria-label="Toggle navigation menu"
            aria-expanded={mobileMenuOpen}
          >
            {mobileMenuOpen ? <CloseIcon size={20} /> : <MenuIcon size={20} />}
          </button>
        </div>
      </div>
    </header>
  );
};

export default Navbar;

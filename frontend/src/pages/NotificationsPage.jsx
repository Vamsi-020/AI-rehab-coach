import React, { useMemo, useState } from 'react';
import Sidebar from '../components/common/Sidebar';
import PageHeader from '../components/common/PageHeader';
import Card from '../components/common/Card';
import Button from '../components/common/Button';
import {
  AlertCircleIcon,
  BellIcon,
  CheckCircleIcon,
  RefreshIcon,
} from '../components/common/Icons';
import { useAuth } from '../context/AuthContext';
import {
  formatRelativeTime,
  getNotificationBadgeMeta,
  NOTIFICATION_CATEGORIES,
  resolveNotificationCategory,
  useNotifications,
} from '../context/NotificationContext';
import { canAccessPage } from '../utils/roles';

const PREFERENCE_ITEMS = [
  {
    key: 'appointments',
    label: 'Appointments',
    description: 'Appointment created, confirmed, rescheduled, and cancelled alerts.',
  },
  {
    key: 'billing',
    label: 'Billing & Payments',
    description: 'Invoice issued, updated, voided, and payment confirmation updates.',
  },
  {
    key: 'rehabilitation',
    label: 'Rehabilitation Plans',
    description: 'New exercise prescriptions, plan updates, and care-team assignments.',
  },
  {
    key: 'progress',
    label: 'Progress & Feedback',
    description: 'Completed workout summaries, recovery milestones, and physiotherapist notes.',
  },
];

function formatExactDateTime(isoString) {
  if (!isoString) return '—';
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return '—';
  return dt.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const NotificationsPage = ({ onNavigate }) => {
  const { user, isAuthenticated } = useAuth();
  const {
    notifications,
    unreadCount,
    categoryUnreadCounts,
    loading,
    error,
    preferences,
    prefsLoading,
    prefsSaving,
    lastSyncedAt,
    refreshNotifications,
    markAsRead,
    markAllAsRead,
    savePreferences,
  } = useNotifications();

  const [selectedCategory, setSelectedCategory] = useState('all');
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [actionStatus, setActionStatus] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [markingId, setMarkingId] = useState(null);

  const filteredNotifications = useMemo(() => {
    return notifications.filter((item) => {
      if (unreadOnly && item.is_read) return false;
      if (selectedCategory !== 'all' && resolveNotificationCategory(item) !== selectedCategory) {
        return false;
      }
      return true;
    });
  }, [notifications, selectedCategory, unreadOnly]);

  const handleMarkSingleRead = async (notificationId) => {
    setActionError(null);
    setMarkingId(notificationId);
    try {
      await markAsRead(notificationId);
    } catch (err) {
      setActionError(err?.message || 'Could not update notification status.');
    } finally {
      setMarkingId(null);
    }
  };

  const handleMarkAllRead = async () => {
    setActionError(null);
    setActionStatus(null);
    setMarkingAll(true);
    try {
      const catArg = selectedCategory !== 'all' ? selectedCategory : null;
      const res = await markAllAsRead(catArg);
      setActionStatus(res?.message || 'Notifications marked as read.');
    } catch (err) {
      setActionError(err?.message || 'Failed to mark notifications as read.');
    } finally {
      setMarkingAll(false);
    }
  };

  const handleTogglePref = async (prefKey) => {
    setActionError(null);
    setActionStatus(null);
    const nextValue = !preferences[prefKey];
    try {
      await savePreferences({ [prefKey]: nextValue });
      const meta = PREFERENCE_ITEMS.find((p) => p.key === prefKey);
      setActionStatus(
        `${meta?.label || prefKey} notifications ${nextValue ? 'enabled' : 'paused'}.`
      );
    } catch (err) {
      setActionError(err?.message || 'Unable to save notification preferences.');
    }
  };

  const handleOpenDestination = async (notif) => {
    if (!notif.is_read) {
      await handleMarkSingleRead(notif.id);
    }
    const pageTarget = String(notif.action_url || '').replace(/^#/, '').trim();
    if (pageTarget && canAccessPage(pageTarget, isAuthenticated, user?.role)) {
      onNavigate(pageTarget);
    }
  };

  const unreadInSelectedCategory = selectedCategory === 'all'
    ? unreadCount
    : (categoryUnreadCounts?.[selectedCategory] ??
      notifications.filter((n) => !n.is_read && resolveNotificationCategory(n) === selectedCategory).length);

  return (
    <div className="dashboard-layout">
      <Sidebar activePage="notifications" onNavigate={onNavigate} />
      <main className="dashboard-content">
        <PageHeader
          badge="Unified Notification Center"
          title="Notifications & Preferences"
          description="Live status alerts, history, and category delivery preferences across appointments, billing, rehabilitation, and progress."
          actions={
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <Button
                variant="outline"
                size="sm"
                icon={RefreshIcon}
                onClick={() => refreshNotifications({ silent: false })}
                disabled={loading}
              >
                {loading ? 'Refreshing…' : 'Refresh'}
              </Button>
              <Button
                id="notif-center-mark-all-btn"
                variant="primary"
                size="sm"
                icon={CheckCircleIcon}
                onClick={handleMarkAllRead}
                disabled={markingAll || unreadInSelectedCategory === 0}
              >
                {markingAll
                  ? 'Updating…'
                  : selectedCategory === 'all'
                  ? `Mark All Read (${unreadCount})`
                  : `Mark Category Read (${unreadInSelectedCategory})`}
              </Button>
            </div>
          }
        />

        {(actionStatus || actionError) && (
          <div
            role="status"
            style={{
              marginBottom: 18,
              padding: '10px 14px',
              borderRadius: 'var(--radius-md, 8px)',
              border: `1px solid ${actionError ? '#fecaca' : '#bbf7d0'}`,
              background: actionError ? '#fef2f2' : '#f0fdf4',
              color: actionError ? '#b91c1c' : '#166534',
              fontSize: '0.88rem',
              fontWeight: 600,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
            }}
          >
            <span>{actionError || actionStatus}</span>
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                setActionStatus(null);
              }}
              style={{
                background: 'none',
                border: 'none',
                color: 'inherit',
                cursor: 'pointer',
                fontWeight: 700,
              }}
            >
              ✕
            </button>
          </div>
        )}

        <style>{`
          .notif-center-grid {
            display: grid;
            grid-template-columns: minmax(0, 2fr) minmax(280px, 1fr);
            gap: 20px;
            align-items: start;
          }
          @media (max-width: 960px) {
            .notif-center-grid {
              grid-template-columns: 1fr;
            }
          }
        `}</style>

        <div className="notif-center-grid">
          {/* Left column: History & Category Filter */}
          <Card style={{ padding: 0, overflow: 'hidden' }}>
            <div
              style={{
                padding: '16px 20px',
                borderBottom: '1px solid var(--border-subtle, #e2e8f0)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 12,
                flexWrap: 'wrap',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {NOTIFICATION_CATEGORIES.map((cat) => {
                  const isSelected = selectedCategory === cat.id;
                  const catUnread =
                    cat.id === 'all'
                      ? unreadCount
                      : (categoryUnreadCounts?.[cat.id] ??
                        notifications.filter((n) => !n.is_read && resolveNotificationCategory(n) === cat.id).length);
                  return (
                    <button
                      key={cat.id}
                      id={`notif-category-tab-${cat.id}`}
                      type="button"
                      onClick={() => setSelectedCategory(cat.id)}
                      style={{
                        border: isSelected ? '1px solid var(--primary-600, #2563eb)' : '1px solid var(--border-subtle, #e2e8f0)',
                        background: isSelected ? 'var(--primary-600, #2563eb)' : '#fff',
                        color: isSelected ? '#fff' : 'var(--text-main)',
                        borderRadius: 999,
                        padding: '5px 12px',
                        fontSize: '0.82rem',
                        fontWeight: 600,
                        cursor: 'pointer',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                        fontFamily: 'inherit',
                      }}
                    >
                      <span>{cat.label}</span>
                      {catUnread > 0 && (
                        <span
                          style={{
                            fontSize: '0.7rem',
                            fontWeight: 800,
                            borderRadius: 999,
                            padding: '1px 6px',
                            background: isSelected ? 'rgba(255,255,255,0.22)' : 'var(--primary-100, #dbeafe)',
                            color: isSelected ? '#fff' : 'var(--primary-700, #1d4ed8)',
                          }}
                        >
                          {catUnread}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              <label
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 6,
                  fontSize: '0.82rem',
                  fontWeight: 600,
                  color: 'var(--text-muted)',
                  cursor: 'pointer',
                }}
              >
                <input
                  id="notif-unread-only-checkbox"
                  type="checkbox"
                  checked={unreadOnly}
                  onChange={(e) => setUnreadOnly(e.target.checked)}
                />
                Unread only
              </label>
            </div>

            {/* Loading State */}
            {loading && notifications.length === 0 && (
              <div style={{ padding: '42px 24px', textAlign: 'center', color: 'var(--text-muted)' }}>
                Loading your notifications…
              </div>
            )}

            {/* Error State */}
            {!loading && error && notifications.length === 0 && (
              <div style={{ padding: '40px 24px', textAlign: 'center' }}>
                <AlertCircleIcon size={32} style={{ color: '#dc2626', marginBottom: 8 }} />
                <p style={{ margin: '0 0 14px', color: '#dc2626', fontWeight: 600 }}>{error}</p>
                <Button variant="outline" size="sm" onClick={() => refreshNotifications({ silent: false })}>
                  Try Again
                </Button>
              </div>
            )}

            {/* Empty State */}
            {!loading && !error && filteredNotifications.length === 0 && (
              <div style={{ padding: '48px 24px', textAlign: 'center', color: 'var(--text-muted)' }}>
                <BellIcon size={34} style={{ opacity: 0.35, marginBottom: 10 }} />
                <h3 style={{ margin: '0 0 6px', color: 'var(--text-main)', fontSize: '1rem' }}>
                  No notifications to show
                </h3>
                <p style={{ margin: 0, fontSize: '0.88rem' }}>
                  {unreadOnly
                    ? 'You have read all notifications in this view.'
                    : 'Notifications for this category will appear here as activity occurs.'}
                </p>
              </div>
            )}

            {/* Notification List */}
            {filteredNotifications.length > 0 && (
              <div>
                {filteredNotifications.map((item) => {
                  const badge = getNotificationBadgeMeta(item);
                  const destPage = String(item.action_url || '').replace(/^#/, '').trim();
                  const canOpen = Boolean(destPage && canAccessPage(destPage, isAuthenticated, user?.role));

                  return (
                    <div
                      key={item.id}
                      data-testid={`notification-history-row-${item.id}`}
                      style={{
                        padding: '16px 20px',
                        borderBottom: '1px solid var(--border-subtle, #f1f5f9)',
                        borderLeft: item.is_read ? '4px solid transparent' : '4px solid var(--primary-600, #2563eb)',
                        background: item.is_read ? '#fff' : 'var(--primary-50, #eff6ff)',
                        display: 'flex',
                        justifyContent: 'space-between',
                        gap: 14,
                        flexWrap: 'wrap',
                      }}
                    >
                      <div style={{ flex: '1 1 320px', minWidth: 0 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
                          <span
                            style={{
                              fontSize: '0.72rem',
                              fontWeight: 700,
                              background: badge.bg,
                              color: badge.color,
                              borderRadius: 999,
                              padding: '2px 9px',
                            }}
                          >
                            {badge.label}
                          </span>
                          {!item.is_read && (
                            <span
                              style={{
                                fontSize: '0.7rem',
                                fontWeight: 700,
                                color: 'var(--primary-700, #1d4ed8)',
                              }}
                            >
                              ● Unread
                            </span>
                          )}
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                            {formatExactDateTime(item.created_at)} ({formatRelativeTime(item.created_at)})
                          </span>
                        </div>

                        <div style={{ fontWeight: item.is_read ? 600 : 700, fontSize: '0.96rem', color: 'var(--text-main)', marginBottom: 4 }}>
                          {item.title}
                        </div>
                        <p style={{ margin: 0, fontSize: '0.86rem', color: 'var(--text-muted)', lineHeight: 1.5 }}>
                          {item.message}
                        </p>
                      </div>

                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, alignSelf: 'center' }}>
                        {canOpen && (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => handleOpenDestination(item)}
                          >
                            View
                          </Button>
                        )}
                        {!item.is_read && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={markingId === item.id}
                            onClick={() => handleMarkSingleRead(item.id)}
                          >
                            {markingId === item.id ? 'Saving…' : 'Mark Read'}
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          {/* Right column: User Notification Preferences & Polling Sync Status */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <Card>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
                <h2 style={{ margin: 0, fontSize: '1.05rem', fontWeight: 700 }}>
                  Notification Preferences
                </h2>
                {prefsSaving && (
                  <span style={{ fontSize: '0.76rem', color: 'var(--primary-600, #2563eb)', fontWeight: 600 }}>
                    Saving…
                  </span>
                )}
              </div>
              <p style={{ margin: '0 0 14px', fontSize: '0.82rem', color: 'var(--text-muted)', lineHeight: 1.45 }}>
                Choose which categories deliver new alerts to your account. Existing notification history is always preserved.
              </p>

              {prefsLoading ? (
                <div style={{ padding: '16px 0', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                  Loading preferences…
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  {PREFERENCE_ITEMS.map((pref) => {
                    const enabled = preferences[pref.key] !== false;
                    return (
                      <label
                        key={pref.key}
                        htmlFor={`pref-toggle-${pref.key}`}
                        style={{
                          display: 'flex',
                          alignItems: 'flex-start',
                          justifyContent: 'space-between',
                          gap: 12,
                          padding: '10px 12px',
                          borderRadius: 'var(--radius-md, 8px)',
                          border: '1px solid var(--border-subtle, #e2e8f0)',
                          background: enabled ? '#fff' : 'var(--bg-subtle, #f8fafc)',
                          cursor: prefsSaving ? 'wait' : 'pointer',
                        }}
                      >
                        <div>
                          <div style={{ fontWeight: 600, fontSize: '0.88rem', color: 'var(--text-main)' }}>
                            {pref.label}
                          </div>
                          <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: 2, lineHeight: 1.38 }}>
                            {pref.description}
                          </div>
                        </div>
                        <input
                          id={`pref-toggle-${pref.key}`}
                          type="checkbox"
                          checked={enabled}
                          disabled={prefsSaving}
                          onChange={() => handleTogglePref(pref.key)}
                          style={{ width: 18, height: 18, marginTop: 2, accentColor: 'var(--primary-600, #2563eb)' }}
                        />
                      </label>
                    );
                  })}
                </div>
              )}
            </Card>

            <Card>
              <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', lineHeight: 1.5 }}>
                <strong style={{ color: 'var(--text-main)', display: 'block', marginBottom: 4 }}>
                  Live Updates Enabled
                </strong>
                Notifications automatically check for new updates every 30 seconds while this tab is active.
                <div style={{ marginTop: 8, fontSize: '0.75rem' }}>
                  Last synced: {lastSyncedAt ? formatExactDateTime(lastSyncedAt) : 'Syncing…'}
                </div>
              </div>
            </Card>
          </div>
        </div>
      </main>
    </div>
  );
};

export default NotificationsPage;

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { useAuth } from './AuthContext';
import {
  getNotificationPreferences,
  getNotifications,
  getUnreadNotificationCount,
  markAllNotificationsRead,
  markNotificationRead,
  updateNotificationPreferences,
} from '../api/client';

export const NOTIFICATION_POLL_INTERVAL_MS = 30_000;
export const MIN_FOCUS_SYNC_GAP_MS = 10_000;

export const NOTIFICATION_CATEGORIES = [
  { id: 'all', label: 'All' },
  { id: 'appointments', label: 'Appointments' },
  { id: 'billing', label: 'Billing' },
  { id: 'rehabilitation', label: 'Rehabilitation' },
  { id: 'progress', label: 'Progress' },
];

export const DEFAULT_NOTIFICATION_PREFS = {
  appointments: true,
  billing: true,
  rehabilitation: true,
  progress: true,
  updated_at: null,
};

const TYPE_TO_CATEGORY_MAP = {
  appointment_created: 'appointments',
  appointment_confirmed: 'appointments',
  appointment_rescheduled: 'appointments',
  appointment_cancelled: 'appointments',
  appointment_updated: 'appointments',
  billing_invoice: 'billing',
  billing_payment: 'billing',
  routine_reminder: 'rehabilitation',
  prescription_assigned: 'rehabilitation',
  prescription_updated: 'rehabilitation',
  patient_assigned: 'rehabilitation',
  clinical_feedback: 'progress',
  milestone_unlocked: 'progress',
  kinematic_alert: 'progress',
  session_completed: 'progress',
  system: 'system',
};

const CATEGORY_BADGE_STYLES = {
  appointments: {
    bg: 'var(--primary-100, #dbeafe)',
    color: 'var(--primary-700, #1d4ed8)',
    label: 'Appointments',
  },
  billing: {
    bg: 'var(--warning-100, #fef3c7)',
    color: 'var(--warning-700, #b45309)',
    label: 'Billing',
  },
  rehabilitation: {
    bg: 'var(--success-100, #dcfce7)',
    color: 'var(--success-700, #15803d)',
    label: 'Rehab',
  },
  progress: {
    bg: '#ede9fe',
    color: '#6d28d9',
    label: 'Progress',
  },
  system: {
    bg: 'var(--bg-subtle, #f4f4f5)',
    color: 'var(--text-muted, #6b7280)',
    label: 'System',
  },
};

export function resolveNotificationCategory(notification) {
  if (!notification) return 'system';
  if (notification.category && CATEGORY_BADGE_STYLES[notification.category]) {
    return notification.category;
  }
  return TYPE_TO_CATEGORY_MAP[String(notification.type || '').toLowerCase()] || 'system';
}

export function getNotificationBadgeMeta(notificationOrType) {
  if (typeof notificationOrType === 'string') {
    const cat = TYPE_TO_CATEGORY_MAP[notificationOrType.toLowerCase()] || (
      CATEGORY_BADGE_STYLES[notificationOrType.toLowerCase()] ? notificationOrType.toLowerCase() : 'system'
    );
    return CATEGORY_BADGE_STYLES[cat] || CATEGORY_BADGE_STYLES.system;
  }
  const cat = resolveNotificationCategory(notificationOrType);
  return CATEGORY_BADGE_STYLES[cat] || CATEGORY_BADGE_STYLES.system;
}

export function formatRelativeTime(dateStr) {
  if (!dateStr) return '';
  const diff = Date.now() - new Date(dateStr).getTime();
  if (Number.isNaN(diff)) return '';
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

const NotificationContext = createContext(null);

export const NotificationProvider = ({ children }) => {
  const { isAuthenticated, user } = useAuth();
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [categoryUnreadCounts, setCategoryUnreadCounts] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [preferences, setPreferences] = useState(DEFAULT_NOTIFICATION_PREFS);
  const [prefsLoading, setPrefsLoading] = useState(false);
  const [prefsSaving, setPrefsSaving] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState(null);
  const unreadRef = useRef(0);
  const lastSyncMsRef = useRef(0);
  const inFlightFetchRef = useRef(null);

  useEffect(() => {
    unreadRef.current = unreadCount;
  }, [unreadCount]);

  const fetchNotifications = useCallback(async ({ silent = false } = {}) => {
    if (!isAuthenticated) return;
    if (inFlightFetchRef.current) {
      return inFlightFetchRef.current;
    }
    if (!silent) {
      setLoading(true);
    }
    setError(null);
    const req = getNotifications({ limit: 100 })
      .then((data) => {
        if (Array.isArray(data?.notifications)) {
          setNotifications(data.notifications);
          const nextUnread = typeof data.unread_count === 'number'
            ? data.unread_count
            : data.notifications.filter((n) => !n.is_read).length;
          setUnreadCount(nextUnread);
          if (data.category_unread_counts && typeof data.category_unread_counts === 'object') {
            setCategoryUnreadCounts(data.category_unread_counts);
          }
          lastSyncMsRef.current = Date.now();
          setLastSyncedAt(new Date(lastSyncMsRef.current).toISOString());
        }
      })
      .catch((err) => {
        setError(err?.message || 'Unable to load notifications.');
      })
      .finally(() => {
        inFlightFetchRef.current = null;
        if (!silent) {
          setLoading(false);
        }
      });
    inFlightFetchRef.current = req;
    return req;
  }, [isAuthenticated]);

  const fetchPreferences = useCallback(async () => {
    if (!isAuthenticated) return;
    setPrefsLoading(true);
    try {
      const data = await getNotificationPreferences();
      if (data && typeof data === 'object') {
        setPreferences({
          appointments: data.appointments !== false,
          billing: data.billing !== false,
          rehabilitation: data.rehabilitation !== false,
          progress: data.progress !== false,
          updated_at: data.updated_at || null,
        });
      }
    } catch {
      // Keep default preference toggles cleanly if unavailable
    } finally {
      setPrefsLoading(false);
    }
  }, [isAuthenticated]);

  const pollUnreadAndSync = useCallback(async () => {
    if (!isAuthenticated) return;
    try {
      const countRes = await getUnreadNotificationCount();
      if (typeof countRes?.unread_count === 'number') {
        if (countRes.unread_count !== unreadRef.current) {
          await fetchNotifications({ silent: true });
        } else {
          setLastSyncedAt(new Date().toISOString());
        }
      }
    } catch {
      // Fall back quietly during background poll
    }
  }, [isAuthenticated, fetchNotifications]);

  useEffect(() => {
    if (!isAuthenticated || !user?._id && !user?.id && !user?.email) {
      setNotifications([]);
      setUnreadCount(0);
      setCategoryUnreadCounts({});
      setPreferences(DEFAULT_NOTIFICATION_PREFS);
      setError(null);
      return;
    }

    fetchNotifications();
    fetchPreferences();

    const intervalId = setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        pollUnreadAndSync();
      }
    }, NOTIFICATION_POLL_INTERVAL_MS);

    const handleVisibility = () => {
      if (
        document.visibilityState === 'visible' &&
        Date.now() - lastSyncMsRef.current >= MIN_FOCUS_SYNC_GAP_MS
      ) {
        fetchNotifications({ silent: true });
      }
    };
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', handleVisibility);
    }

    return () => {
      clearInterval(intervalId);
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', handleVisibility);
      }
    };
  }, [isAuthenticated, user?._id, user?.id, user?.email, fetchNotifications, fetchPreferences, pollUnreadAndSync]);

  const markAsRead = useCallback(async (notificationId) => {
    await markNotificationRead(notificationId);
    setNotifications((prev) => {
      const next = prev.map((n) =>
        n.id === notificationId ? { ...n, is_read: true, read_at: n.read_at || new Date().toISOString() } : n
      );
      const nextCat = {};
      for (const n of next) {
        if (!n.is_read) {
          const cat = resolveNotificationCategory(n);
          nextCat[cat] = (nextCat[cat] || 0) + 1;
        }
      }
      setCategoryUnreadCounts(nextCat);
      return next;
    });
    setUnreadCount((prev) => Math.max(0, prev - 1));
  }, []);

  const markAllAsRead = useCallback(async (category = null) => {
    const res = await markAllNotificationsRead(category);
    const activeCat = category && category !== 'all' ? category : null;
    setNotifications((prev) => {
      const nowIso = new Date().toISOString();
      const next = prev.map((n) => {
        if (n.is_read) return n;
        if (activeCat && resolveNotificationCategory(n) !== activeCat) {
          return n;
        }
        return { ...n, is_read: true, read_at: n.read_at || nowIso };
      });
      const nextCat = {};
      for (const n of next) {
        if (!n.is_read) {
          const cat = resolveNotificationCategory(n);
          nextCat[cat] = (nextCat[cat] || 0) + 1;
        }
      }
      setCategoryUnreadCounts(nextCat);
      return next;
    });
    if (typeof res?.unread_count === 'number') {
      setUnreadCount(res.unread_count);
    } else if (!activeCat) {
      setUnreadCount(0);
    }
    return res;
  }, []);

  const savePreferences = useCallback(async (nextPatch) => {
    setPrefsSaving(true);
    try {
      const saved = await updateNotificationPreferences(nextPatch);
      setPreferences({
        appointments: saved.appointments !== false,
        billing: saved.billing !== false,
        rehabilitation: saved.rehabilitation !== false,
        progress: saved.progress !== false,
        updated_at: saved.updated_at || new Date().toISOString(),
      });
      return saved;
    } finally {
      setPrefsSaving(false);
    }
  }, []);

  return (
    <NotificationContext.Provider
      value={{
        notifications,
        unreadCount,
        categoryUnreadCounts,
        loading,
        error,
        preferences,
        prefsLoading,
        prefsSaving,
        lastSyncedAt,
        refreshNotifications: fetchNotifications,
        refreshPreferences: fetchPreferences,
        markAsRead,
        markAllAsRead,
        savePreferences,
      }}
    >
      {children}
    </NotificationContext.Provider>
  );
};

export function useNotifications() {
  const ctx = useContext(NotificationContext);
  if (!ctx) {
    throw new Error('useNotifications must be used inside a NotificationProvider');
  }
  return ctx;
}

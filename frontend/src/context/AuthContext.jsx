/**
 * AuthContext — global authentication state for the React app.
 *
 * Provides:
 *   - user        Current user object (or null)
 *   - token       JWT access token string (or null)
 *   - isAuthenticated  Boolean derived from token presence
 *   - login(email, password)           → calls API, stores token + user
 *   - register(name, email, pwd, role) → calls API, stores token + user
 *   - logout()                         → clears token + user
 *
 * State is persisted to localStorage so refreshes don't log users out.
 */

import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import * as api from '../api/client';
import { isValidRole, normalizeRole } from '../utils/roles';

// ---------------------------------------------------------------------------
// Context + hook
// ---------------------------------------------------------------------------

const AuthContext = createContext(null);

/**
 * useAuth — consume the AuthContext from any child component.
 * Throws if called outside of <AuthProvider>.
 */
export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside <AuthProvider>');
  }
  return ctx;
}

// ---------------------------------------------------------------------------
// Provider
// ---------------------------------------------------------------------------

const TOKEN_KEY = 'rehab_token';
const USER_KEY = 'rehab_user';

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY) ?? null);
  const [user, setUser] = useState(() => {
    const saved = localStorage.getItem(USER_KEY);
    try {
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });

  const [verifiedToken, setVerifiedToken] = useState(null);
  const [failedToken, setFailedToken] = useState(null);
  const authVerified = Boolean(token && verifiedToken === token);
  const verifyingAuth = Boolean(token && verifiedToken !== token && failedToken !== token);

  // Keep localStorage in sync whenever token / user changes
  useEffect(() => {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  }, [token]);

  useEffect(() => {
    if (user) {
      localStorage.setItem(USER_KEY, JSON.stringify(user));
    } else {
      localStorage.removeItem(USER_KEY);
    }
  }, [user]);

  /**
   * Validate an existing persisted session against /auth/me on startup / token changes
   * so client-side localStorage edits cannot spoof an unauthorized role and expired
   * tokens are cleared promptly.
   */
  useEffect(() => {
    if (!token || verifiedToken === token || failedToken === token) {
      return undefined;
    }

    let cancelled = false;

    api
      .getMe()
      .then((verifiedUser) => {
        if (cancelled) return;
        const verifiedRole = normalizeRole(verifiedUser?.role);
        if (!isValidRole(verifiedRole)) {
          setVerifiedToken(null);
          setFailedToken(token);
          setToken(null);
          setUser(null);
          return;
        }
        setFailedToken(null);
        setUser({ ...verifiedUser, role: verifiedRole });
        setVerifiedToken(token);
      })
      .catch((err) => {
        if (cancelled) return;
        setVerifiedToken(null);
        setFailedToken(token);
        if (err?.status === 401 || err?.status === 403) {
          setToken(null);
          setUser(null);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [token, verifiedToken, failedToken]);

  // Clear local auth session if any authenticated API call rejects with HTTP 401
  useEffect(() => {
    const handleUnauthorized = () => {
      setVerifiedToken(null);
      setFailedToken(null);
      setToken(null);
      setUser(null);
      try {
        window.sessionStorage?.removeItem('rehab_active_exercise');
      } catch {
        // ignore storage errors
      }
    };
    window.addEventListener('auth:unauthorized', handleUnauthorized);
    return () => window.removeEventListener('auth:unauthorized', handleUnauthorized);
  }, []);

  // ---------------------------------------------------------------------------
  // Actions
  // ---------------------------------------------------------------------------

  /**
   * Log in with email + password.
   * Authenticates via /auth/login, verifies the active session via /auth/me,
   * and validates the authoritative role returned by MongoDB before persisting.
   */
  const login = useCallback(async (email, password) => {
    const data = await api.login(email, password);
    if (!data?.access_token) {
      throw new Error('Authentication response did not include an access token.');
    }

    localStorage.setItem(TOKEN_KEY, data.access_token);

    let sessionUser = data.user;
    try {
      const verifiedUser = await api.getMe();
      if (verifiedUser) {
        sessionUser = verifiedUser;
      }
    } catch (err) {
      if (err?.status === 401 || err?.status === 403) {
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(USER_KEY);
        throw err;
      }
    }

    const actualRole = normalizeRole(sessionUser?.role);
    if (!isValidRole(actualRole)) {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
      throw new Error('Authenticated session does not contain a valid user role.');
    }

    const normalizedUser = { ...sessionUser, role: actualRole };
    localStorage.setItem(USER_KEY, JSON.stringify(normalizedUser));
    setFailedToken(null);
    setVerifiedToken(data.access_token);
    setToken(data.access_token);
    setUser(normalizedUser);
    return normalizedUser;
  }, []);

  /**
   * Register a new patient account for clinic approval.
   * Newly self-registered patients start as status='pending' / is_active=false and are NOT logged in automatically.
   */
  const register = useCallback(async (full_name, email, password, options = {}) => {
    const data = await api.register(full_name, email, password, {
      role: 'patient',
      ...(options || {}),
    });
    return data;
  }, []);

  /**
   * Log out — clears all stored auth and active session selection state.
   */
  const logout = useCallback(() => {
    setVerifiedToken(null);
    setFailedToken(null);
    setToken(null);
    setUser(null);
    try {
      window.sessionStorage?.removeItem('rehab_active_exercise');
    } catch {
      // ignore storage errors
    }
  }, []);

  // ---------------------------------------------------------------------------
  // Context value
  // ---------------------------------------------------------------------------

  const value = {
    user,
    token,
    isAuthenticated: Boolean(token && authVerified && isValidRole(user?.role)),
    verifyingAuth,
    login,
    register,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

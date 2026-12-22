import React, { useState } from 'react';
import {
  HeartPulseIcon,
  UserIcon,
  StethoscopeIcon,
  ShieldCheckIcon,
  ArrowRightIcon,
  AlertCircleIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import PasswordInput from '../components/auth/PasswordInput';
import { useAuth } from '../context/AuthContext';
import { getDefaultDashboardPage, resolvePostLoginPage } from '../utils/roles';
import { validateLoginFields } from '../utils/authValidation';

const ROLE_CONFIGS = [
  {
    id: 'patient',
    label: 'Patient',
    icon: UserIcon,
    heading: 'Welcome Back, Patient',
    subtitle: 'Sign in to access your rehabilitation workspace.',
    buttonLabel: 'Sign In as Patient',
  },
  {
    id: 'physiotherapist',
    label: 'Physiotherapist',
    icon: StethoscopeIcon,
    heading: 'Welcome Back, Physiotherapist',
    subtitle: 'Sign in to access your physiotherapy workspace.',
    buttonLabel: 'Sign In as Physiotherapist',
  },
  {
    id: 'admin',
    label: 'Admin',
    icon: ShieldCheckIcon,
    heading: 'Welcome Back, Admin',
    subtitle: 'Sign in to access your clinic administration workspace.',
    buttonLabel: 'Sign In as Admin',
  },
];

const LoginPage = ({ onNavigate, initialRole = 'patient' }) => {
  const { login } = useAuth();

  // Safe neutral fallback to patient when missing/invalid; never defaults to admin.
  const selectedOption =
    ROLE_CONFIGS.find((opt) => opt.id === initialRole) || ROLE_CONFIGS[0];
  const RoleIcon = selectedOption.icon;

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loading) return;

    const validationError = validateLoginFields({ email, password });
    if (validationError) {
      setError(validationError);
      return;
    }

    setError('');
    setLoading(true);

    try {
      // Authenticate via backend; the displayed portal never overrides MongoDB's stored role.
      const user = await login(email.trim(), password);
      const targetPage = resolvePostLoginPage(user);
      onNavigate(targetPage || getDefaultDashboardPage(user?.role));
    } catch (err) {
      setError(err.message || 'Sign in failed. Please check your email and password.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-page-container">
      <div className="auth-card">
        <div className="auth-header">
          <div className="auth-logo-mark">
            <HeartPulseIcon size={24} />
          </div>
          <div
            className="auth-selected-role-indicator"
            data-role={selectedOption.id}
          >
            <RoleIcon size={14} />
            <span>{selectedOption.label} Portal</span>
          </div>
          <h2>{selectedOption.heading}</h2>
          <p>{selectedOption.subtitle}</p>
        </div>

        <form onSubmit={handleSubmit} noValidate aria-busy={loading}>
          {error && (
            <div className="auth-error-banner" role="alert">
              <AlertCircleIcon size={16} />
              <div>
                <span>{error}</span>
                {error.toLowerCase().includes('pending') && (
                  <div style={{ fontSize: '0.8rem', marginTop: 4, opacity: 0.9 }}>
                    Your clinic administrator or referred physiotherapist must approve your registration before sign-in is enabled.
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="form-group">
            <label className="form-label" htmlFor="login-email">
              Email Address <span className="auth-required-star">*</span>
            </label>
            <input
              id="login-email"
              type="email"
              className="form-input"
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                if (error) setError('');
              }}
              placeholder="name@example.com"
              autoComplete="email"
              required
              disabled={loading}
            />
          </div>

          <div className="form-group">
            <div className="auth-label-row">
              <label className="form-label" htmlFor="login-password" style={{ margin: 0 }}>
                Password <span className="auth-required-star">*</span>
              </label>
              <span className="auth-inline-note">
                Contact admin for password resets
              </span>
            </div>
            <PasswordInput
              id="login-password"
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
                if (error) setError('');
              }}
              placeholder="Enter your password"
              autoComplete="current-password"
              required
              disabled={loading}
            />
          </div>

          <Button
            type="submit"
            variant="primary"
            size="lg"
            fullWidth
            icon={ArrowRightIcon}
            iconPosition="right"
            disabled={loading}
          >
            {loading ? 'Signing In…' : selectedOption.buttonLabel}
          </Button>
        </form>

        <div className="auth-demo-banner">
          <strong>Role-Verified Login:</strong> Credentials are authenticated against MongoDB and routed by your account role.
        </div>

        <div className="auth-footer-links">
          {selectedOption.id === 'patient' && (
            <div>
              Don&apos;t have an account?{' '}
              <button
                type="button"
                className="auth-link-btn"
                onClick={() => onNavigate('register')}
                disabled={loading}
              >
                Register Here
              </button>
            </div>
          )}
          <div>
            <button
              type="button"
              className="auth-link-btn auth-link-muted"
              onClick={() => onNavigate('role-select', { reason: 'signin' })}
              disabled={loading}
            >
              Switch role portal
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default LoginPage;

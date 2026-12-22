import React, { useState } from 'react';
import {
  HeartPulseIcon,
  ArrowRightIcon,
  UserIcon,
  AlertCircleIcon,
  CheckCircleIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import PasswordInput from '../components/auth/PasswordInput';
import { useAuth } from '../context/AuthContext';
import { validateRegistrationFields } from '../utils/authValidation';

const CONDITION_LABELS = {
  knee_rehab: 'Knee Rehabilitation (ACL/Meniscus/Post-Op)',
  shoulder_mobility: 'Shoulder Mobility & Rotator Cuff',
  lumbar_spine: 'Spine & Lower Back Stability',
  ankle_gait: 'Ankle & Balance Recovery',
};

const RegisterPage = ({ onNavigate }) => {
  const { register } = useAuth();

  const [formData, setFormData] = useState({
    fullName: '',
    email: '',
    password: '',
    conditionType: 'knee_rehab',
    therapistCode: '',
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [submittedRegistration, setSubmittedRegistration] = useState(null);

  const handleChange = (field) => (e) => {
    setFormData((prev) => ({ ...prev, [field]: e.target.value }));
    if (error) setError('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loading) return;

    const validationError = validateRegistrationFields(formData);
    if (validationError) {
      setError(validationError);
      return;
    }

    setError('');
    setLoading(true);
    try {
      const referralCode = formData.therapistCode.trim().toUpperCase();
      const res = await register(formData.fullName.trim(), formData.email.trim(), formData.password, {
        injury_condition: CONDITION_LABELS[formData.conditionType] || 'General Physical Rehabilitation',
        ...(referralCode ? { referral_code: referralCode } : {}),
      });
      setSubmittedRegistration({
        message: res?.message || 'Registration submitted and pending clinical approval.',
        user: res?.user || { email: formData.email.trim(), full_name: formData.fullName.trim() },
        usedReferralCode: Boolean(referralCode),
      });
    } catch (err) {
      setError(err.message || 'Registration failed. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  if (submittedRegistration) {
    return (
      <div className="auth-page-container">
        <div className="auth-card auth-card-register" data-testid="registration-pending-confirmation">
          <div className="auth-header">
            <div
              className="auth-logo-mark"
              style={{ background: 'var(--success-bg, rgba(16, 185, 129, 0.12))', color: 'var(--success-dark, #047857)' }}
            >
              <CheckCircleIcon size={24} />
            </div>
            <div className="auth-selected-role-indicator" data-role="patient">
              <UserIcon size={14} />
              <span>Pending Clinical Approval</span>
            </div>
            <h2>Registration Submitted</h2>
            <p>{submittedRegistration.message}</p>
          </div>

          <div
            style={{
              padding: '14px 16px',
              borderRadius: 'var(--radius-md)',
              background: 'var(--bg-subtle, #f8fafc)',
              border: '1px solid var(--border-subtle, #e2e8f0)',
              marginBottom: 20,
              fontSize: '0.9rem',
              color: 'var(--text-body)',
              lineHeight: 1.55,
            }}
          >
            <p style={{ margin: '0 0 8px' }}>
              <strong>Account:</strong> {submittedRegistration.user?.full_name} ({submittedRegistration.user?.email})
            </p>
            <p style={{ margin: 0 }}>
              {submittedRegistration.usedReferralCode
                ? 'Your referral code linked this request to your physiotherapist for verification. You will be able to sign in as soon as your clinician or a clinic administrator approves your account.'
                : 'Your registration is in the clinic administrator review queue for physiotherapist assignment and approval. You will be able to sign in once approved.'}
            </p>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <Button
              type="button"
              variant="primary"
              size="lg"
              fullWidth
              icon={ArrowRightIcon}
              iconPosition="right"
              onClick={() => onNavigate('login', { role: 'patient' })}
            >
              Go to Patient Sign In
            </Button>
            <Button
              type="button"
              variant="outline"
              size="md"
              fullWidth
              onClick={() => onNavigate('landing')}
            >
              Back to Home
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="auth-page-container">
      <div className="auth-card auth-card-register">
        <div className="auth-header">
          <div className="auth-logo-mark">
            <HeartPulseIcon size={24} />
          </div>
          <div className="auth-selected-role-indicator" data-role="patient">
            <UserIcon size={14} />
            <span>Patient Registration</span>
          </div>
          <h2>Create Your Account</h2>
          <p>Begin your AI-supervised physical rehabilitation</p>
        </div>

        <form onSubmit={handleSubmit} noValidate aria-busy={loading}>
          {error && (
            <div className="auth-error-banner" role="alert">
              <AlertCircleIcon size={16} />
              <span>{error}</span>
            </div>
          )}

          <p className="auth-required-note">
            <span className="auth-required-star">*</span> Indicates required fields for patient enrollment
          </p>

          <div className="auth-form-section">
            <div className="auth-section-title">Account Details</div>

            <div className="form-group">
              <label className="form-label" htmlFor="reg-fullName">
                Full Name <span className="auth-required-star">*</span>
              </label>
              <input
                id="reg-fullName"
                type="text"
                className="form-input"
                value={formData.fullName}
                onChange={handleChange('fullName')}
                placeholder="e.g., Alex Parker"
                autoComplete="name"
                required
                disabled={loading}
              />
            </div>

            <div className="form-group">
              <label className="form-label" htmlFor="reg-email">
                Email Address <span className="auth-required-star">*</span>
              </label>
              <input
                id="reg-email"
                type="email"
                className="form-input"
                value={formData.email}
                onChange={handleChange('email')}
                placeholder="name@example.com"
                autoComplete="email"
                required
                disabled={loading}
              />
            </div>

            <div className="form-group" style={{ marginBottom: 0 }}>
              <label className="form-label" htmlFor="reg-password">
                Password <span className="auth-required-star">*</span>
              </label>
              <PasswordInput
                id="reg-password"
                value={formData.password}
                onChange={handleChange('password')}
                placeholder="Create a strong password"
                autoComplete="new-password"
                ariaDescribedBy="reg-password-hint"
                required
                disabled={loading}
              />
              <div id="reg-password-hint" className="auth-field-hint">
                Minimum 8 characters required (up to 72 UTF-8 bytes).
              </div>
            </div>
          </div>

          <div className="auth-form-section">
            <div className="auth-section-title">Rehabilitation Preferences (Optional)</div>

            <div className="form-group">
              <label className="form-label" htmlFor="conditionType">
                Rehabilitation Focus
              </label>
              <select
                id="conditionType"
                className="form-select"
                value={formData.conditionType}
                onChange={handleChange('conditionType')}
                disabled={loading}
              >
                <option value="knee_rehab">Knee Rehabilitation (ACL/Meniscus/Post-Op)</option>
                <option value="shoulder_mobility">Shoulder Mobility &amp; Rotator Cuff</option>
                <option value="lumbar_spine">Spine &amp; Lower Back Stability</option>
                <option value="ankle_gait">Ankle &amp; Balance Recovery</option>
              </select>
            </div>

            <div className="form-group" style={{ marginBottom: 0 }}>
              <label className="form-label" htmlFor="therapistCode">
                Physiotherapist Referral Code{' '}
                <span className="auth-inline-note">(Optional)</span>
              </label>
              <input
                id="therapistCode"
                type="text"
                className="form-input"
                value={formData.therapistCode}
                onChange={handleChange('therapistCode')}
                placeholder="e.g., PHYSIO-1234"
                disabled={loading}
              />
            </div>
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
            {loading ? 'Creating Account…' : 'Create Patient Account'}
          </Button>
        </form>

        <div className="auth-demo-banner">
          <strong>Clinical Approval Required:</strong> Patient registrations require verification by a clinic administrator or your referred physiotherapist before sign-in is enabled.
        </div>

        <div className="auth-footer-links">
          <div>
            Already have an account?{' '}
            <button
              type="button"
              className="auth-link-btn"
              onClick={() => onNavigate('login', { role: 'patient' })}
              disabled={loading}
            >
              Sign In
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default RegisterPage;

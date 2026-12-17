import React, { Suspense, lazy } from 'react';
import {
  HeartPulseIcon,
  ShieldCheckIcon,
  SparklesIcon,
  StethoscopeIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import RoleCard from '../components/auth/RoleCard';

const RehabHeroAnimation = lazy(() => import('../components/common/RehabHeroAnimation'));

const ROLE_CARDS = [
  {
    id: 'admin',
    title: 'Admin',
    subtitle: 'Clinic Overview & Accounts',
    description: 'Manage patients, physiotherapists, role access, and therapist assignments.',
    icon: ShieldCheckIcon,
    iconBg: 'rgba(124, 58, 237, 0.1)',
    iconColor: '#6d28d9',
    cta: 'Open Admin Login',
  },
  {
    id: 'physiotherapist',
    title: 'Physiotherapist',
    subtitle: 'Clinical Review & Prescriptions',
    description: 'Review assigned patients, track movement quality, and prescribe shoulder routines.',
    icon: StethoscopeIcon,
    iconBg: 'rgba(37, 99, 235, 0.1)',
    iconColor: '#1d4ed8',
    cta: 'Open Physiotherapist Login',
  },
  {
    id: 'patient',
    title: 'Patient',
    subtitle: 'Live AI Exercise Coaching',
    description: 'Perform guided shoulder exercises with webcam posture feedback and voice cues.',
    icon: HeartPulseIcon,
    iconBg: 'rgba(14, 165, 233, 0.12)',
    iconColor: '#0284c7',
    cta: 'Open Patient Login',
  },
];

const LandingPage = ({ onNavigate, roleSelectNotice = null, roleSelectOnly = false }) => {
  return (
    <div className="landing-page">
      <section
        className="landing-hero"
        style={{ minHeight: 'calc(100vh - var(--header-height))' }}
      >
        <div className="hero-content">
          <div className="hero-pill">
            <SparklesIcon size={16} />
            <span>
              {roleSelectOnly
                ? 'AI Rehabilitation Coach • Role-Verified Sign In'
                : 'AI Rehabilitation Coach • Guided Physical Therapy'}
            </span>
          </div>

          {/* Animated Rehabilitation Illustration (below header, above Select Your Role) */}
          {!roleSelectOnly && (
            <div className="rehab-hero-anim-shell">
              <Suspense fallback={<div className="rehab-anim-fallback" aria-hidden="true" />}>
                <RehabHeroAnimation />
              </Suspense>
            </div>
          )}

          {/* Select Your Role Cards */}
          <div className="role-select-section" aria-labelledby="select-your-role-heading">
            <h2 id="select-your-role-heading" className="role-select-heading">
              Select Your Role
            </h2>
            <p className="role-select-subheading">
              Choose your workspace portal to sign in and continue with role-verified access.
            </p>
            {roleSelectNotice && (
              <div
                role="status"
                className="role-select-notice"
                style={{
                  maxWidth: 640,
                  margin: '0 auto 18px',
                  padding: '10px 16px',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--primary-50, #eff6ff)',
                  border: '1px solid var(--primary-200, #bfdbfe)',
                  color: 'var(--primary-800, #1e40af)',
                  fontSize: '0.88rem',
                  fontWeight: 600,
                }}
              >
                {roleSelectNotice}
              </div>
            )}
            <div className="role-cards-grid">
              {ROLE_CARDS.map((card) => (
                <RoleCard
                  key={card.id}
                  card={card}
                  onSelect={() => onNavigate('login', { role: card.id })}
                />
              ))}
            </div>
          </div>

          {roleSelectOnly && (
            <div style={{ marginTop: 24 }}>
              <Button variant="ghost" size="sm" onClick={() => onNavigate('landing')}>
                Back to Home
              </Button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
};

export default LandingPage;

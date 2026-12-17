import React from 'react';
import {
  VideoCameraIcon,
  HeartPulseIcon,
  BarChartIcon,
  StethoscopeIcon,
  ArrowRightIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import { useAuth } from '../context/AuthContext';
import { getDefaultDashboardPage, isValidRole } from '../utils/roles';
import step1SelectImg from '../assets/step-1-select-exercise.jpg';
import step2CameraImg from '../assets/step-2-camera-position.jpg';
import step3GuidanceImg from '../assets/step-3-realtime-guidance.jpg';

const FEATURE_CARDS = [
  {
    title: 'Computer Vision Pose Tracking',
    description:
      'Uses standard webcam input to track key skeletal landmarks, ensuring patients adhere to prescribed degrees of joint flexion and extension.',
    icon: VideoCameraIcon,
  },
  {
    title: 'Immediate Form Correction',
    description:
      'Visual and acoustic cues provide instant guidance whenever compensation patterns or improper spinal curvature are detected.',
    icon: HeartPulseIcon,
  },
  {
    title: 'Range of Motion (ROM) Analytics',
    description:
      'Tracks day-over-day improvement in joint flexibility and endurance, generating clear clinical progress charts for doctors and patients.',
    icon: BarChartIcon,
  },
  {
    title: 'Physiotherapist Prescription Portal',
    description:
      'Clinicians can assign customized routines, set target angle thresholds, monitor patient compliance, and review session highlights remotely.',
    icon: StethoscopeIcon,
  },
];

const REHAB_PROCESS_STEPS = [
  {
    number: 1,
    title: 'Select Prescribed Exercise',
    description: 'Choose your prescribed routine including shoulder abduction and shoulder external rotation.',
    image: step1SelectImg,
    alt: 'Physiotherapist reviewing a prescribed shoulder rehabilitation exercise plan on a tablet with a patient',
  },
  {
    number: 2,
    title: 'Position in Front of Camera',
    description: 'The AI detects your posture in real time. No wearable sensors or specialized hardware required.',
    image: step2CameraImg,
    alt: 'Patient standing in front of a laptop camera with AI posture framing and skeletal alignment guides',
  },
  {
    number: 3,
    title: 'Receive Real-Time Guidance',
    description: 'Perform repetitions while receiving live audio-visual feedback, angle measurement, and rep tracking.',
    image: step3GuidanceImg,
    alt: 'Patient performing a shoulder exercise while a display shows real-time AI joint angle measurement and feedback',
  },
];

const AboutPage = ({ onNavigate }) => {
  const { user, isAuthenticated } = useAuth();
  const hasVerifiedSession = Boolean(isAuthenticated && isValidRole(user?.role));

  const handleExplorePlatform = () => {
    if (hasVerifiedSession) {
      onNavigate(getDefaultDashboardPage(user?.role));
      return;
    }
    onNavigate('role-select', { reason: 'signin' });
  };

  return (
    <div className="landing-page about-page">
      {/* Section 1: Clinical Features */}
      <section className="landing-section about-features-section">
        <div className="section-heading">
          <h2>Clinical Precision Meets Artificial Intelligence</h2>
          <p>Designed for orthopedic recovery, post-surgery rehabilitation, and sports injury prevention.</p>
        </div>

        <div className="features-grid">
          {FEATURE_CARDS.map((feature) => {
            const Icon = feature.icon;
            return (
              <div key={feature.title} className="feature-box">
                <div className="feature-box-icon">
                  <Icon size={22} />
                </div>
                <h4>{feature.title}</h4>
                <p>{feature.description}</p>
              </div>
            );
          })}
        </div>
      </section>

      {/* Section 2: How It Works */}
      <section className="landing-section about-steps-section">
        <div className="section-heading">
          <h2>How It Works</h2>
          <p>Three straightforward steps to effective home rehabilitation.</p>
        </div>

        <div className="steps-container">
          {REHAB_PROCESS_STEPS.map((step) => (
            <div key={step.number} className="step-card">
              <div className="step-card-media">
                <img
                  src={step.image}
                  alt={step.alt}
                  className="step-card-image"
                  width={800}
                  height={600}
                  loading="lazy"
                  decoding="async"
                />
              </div>
              <div className="step-card-body">
                <div className="step-number">{step.number}</div>
                <h4>{step.title}</h4>
                <p>{step.description}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Section 3: Ready to Explore CTA */}
      <section className="landing-section about-cta-section">
        <div className="about-cta-card">
          <h2 className="about-cta-title">Ready to Explore the Platform?</h2>
          <p className="about-cta-desc">
            Test the patient interface, exercise library, or physiotherapist monitoring dashboard.
          </p>
          <Button
            variant="primary"
            size="lg"
            icon={ArrowRightIcon}
            iconPosition="right"
            onClick={handleExplorePlatform}
          >
            Go to Patient Dashboard
          </Button>
        </div>
      </section>
    </div>
  );
};

export default AboutPage;

import React from 'react';

/**
 * RehabHeroAnimation
 *
 * Lightweight, zero-dependency Lottie-style animated SVG/CSS illustration
 * depicting a physiotherapist guiding a patient through a gentle shoulder
 * rehabilitation exercise alongside subtle animated healthcare telemetry cues.
 *
 * Respects prefers-reduced-motion and renders on an off-white/blue/purple palette.
 */
const RehabHeroAnimation = () => {
  return (
    <div
      className="rehab-anim-card"
      role="img"
      aria-label="Animated illustration of a physiotherapist guiding a patient performing shoulder rehabilitation"
    >
      <svg
        className="rehab-anim-scene"
        viewBox="0 0 640 320"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <title>AI Rehabilitation Coach — Guided Physical Therapy</title>
        <defs>
          <linearGradient id="rehabBgGrad" x1="0" y1="0" x2="640" y2="320" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#F8FAFC" />
            <stop offset="55%" stopColor="#EFF6FF" />
            <stop offset="100%" stopColor="#F5F3FF" />
          </linearGradient>
          <linearGradient id="patientTopGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#2563EB" />
            <stop offset="100%" stopColor="#3B82F6" />
          </linearGradient>
          <linearGradient id="purpleAccentGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#7C3AED" />
            <stop offset="100%" stopColor="#6366F1" />
          </linearGradient>
          <linearGradient id="floorGlow" x1="120" y1="0" x2="520" y2="0" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#DBEAFE" stopOpacity="0.2" />
            <stop offset="50%" stopColor="#BFDBFE" stopOpacity="0.7" />
            <stop offset="100%" stopColor="#DDD6FE" stopOpacity="0.25" />
          </linearGradient>
        </defs>

        {/* Clean off-white rounded backdrop */}
        <rect x="0" y="0" width="640" height="320" rx="24" fill="url(#rehabBgGrad)" />

        {/* Ambient subtle clinic shapes */}
        <circle className="rehab-float-slow" cx="155" cy="145" r="95" fill="#DBEAFE" opacity="0.45" />
        <circle className="rehab-float-reverse" cx="475" cy="140" r="88" fill="#EDE9FE" opacity="0.55" />
        <ellipse cx="320" cy="278" rx="215" ry="16" fill="url(#floorGlow)" />

        {/* Subtle geometric clinic grid dots */}
        <g fill="#93C5FD" opacity="0.4">
          <circle cx="52" cy="48" r="2.5" />
          <circle cx="70" cy="48" r="2.5" />
          <circle cx="52" cy="66" r="2.5" />
          <circle cx="70" cy="66" r="2.5" />
          <circle cx="568" cy="252" r="2.5" />
          <circle cx="586" cy="252" r="2.5" />
          <circle cx="568" cy="270" r="2.5" />
        </g>

        {/* Top-left floating ROM / AI Posture Pill */}
        <g className="rehab-badge-left">
          <rect x="44" y="42" width="142" height="46" rx="14" fill="#FFFFFF" stroke="#DBEAFE" strokeWidth="1.5" />
          <circle cx="67" cy="65" r="11" fill="#EFF6FF" />
          <circle className="rehab-pulse-dot" cx="67" cy="65" r="4.5" fill="#2563EB" />
          <rect x="86" y="55" width="76" height="7" rx="3.5" fill="#1E293B" opacity="0.82" />
          <rect x="86" y="68" width="52" height="5" rx="2.5" fill="#6366F1" opacity="0.65" />
        </g>

        {/* Top-right floating Heartbeat / Healthcare Telemetry Pill */}
        <g className="rehab-badge-right">
          <rect x="446" y="38" width="150" height="52" rx="14" fill="#FFFFFF" stroke="#E0E7FF" strokeWidth="1.5" />
          {/* Medical Plus Icon */}
          <rect x="462" y="52" width="24" height="24" rx="7" fill="#F5F3FF" />
          <path d="M474 58v12M468 64h12" stroke="#7C3AED" strokeWidth="2.4" strokeLinecap="round" />
          {/* Animated Heartbeat Line */}
          <path
            className="rehab-ecg-line"
            d="M495 65h12l5-10 6 18 5-12 4 4h14"
            stroke="#2563EB"
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </g>

        {/* Subtle shoulder target angle arc behind patient */}
        <path
          className="rehab-angle-arc"
          d="M236 168 A 56 56 0 0 1 284 114"
          stroke="#60A5FA"
          strokeWidth="2.5"
          strokeDasharray="5 5"
          strokeLinecap="round"
        />

        {/* PATIENT FIGURE (Left-Center) performing gentle shoulder abduction */}
        <g className="rehab-patient-body">
          {/* Legs */}
          <path d="M196 206v62" stroke="#1E293B" strokeWidth="15" strokeLinecap="round" />
          <path d="M222 206v62" stroke="#334155" strokeWidth="15" strokeLinecap="round" />
          {/* Shoes */}
          <ellipse cx="192" cy="272" rx="13" ry="5.5" fill="#2563EB" />
          <ellipse cx="226" cy="272" rx="13" ry="5.5" fill="#1D4ED8" />

          {/* Torso */}
          <rect x="184" y="128" width="50" height="82" rx="20" fill="url(#patientTopGrad)" />
          {/* Collar accent */}
          <path d="M200 128c4 8 14 8 18 0" stroke="#DBEAFE" strokeWidth="3" strokeLinecap="round" />

          {/* Left resting arm */}
          <path d="M188 140c-9 18-10 38-6 54" stroke="#FBBF8A" strokeWidth="11" strokeLinecap="round" />
          <path d="M188 139c-5 10-7 19-7 27" stroke="#2563EB" strokeWidth="12" strokeLinecap="round" />

          {/* Neck & Head */}
          <rect x="203" y="114" width="12" height="16" rx="6" fill="#FDBA8C" />
          <circle cx="209" cy="96" r="21" fill="#FDBA8C" />
          {/* Hair */}
          <path
            d="M189 93c1-13 11-20 22-19 10 1 17 8 18 18-6-5-14-7-22-6-7 1-13 3-18 7Z"
            fill="#1E293B"
          />
          {/* Calm smile */}
          <path d="M205 103c2 2.5 7 2.5 9 0" stroke="#9A3412" strokeWidth="1.8" strokeLinecap="round" />

          {/* Animated Exercising Arm (Shoulder -> Elbow -> Hand raising diagonally) */}
          <g className="rehab-arm-raise">
            {/* Upper sleeve */}
            <path d="M231 140l24 14" stroke="#3B82F6" strokeWidth="13" strokeLinecap="round" />
            {/* Forearm */}
            <path d="M249 150l28 18" stroke="#FDBA8C" strokeWidth="10.5" strokeLinecap="round" />
            {/* Hand */}
            <circle cx="279" cy="170" r="6.5" fill="#FDBA8C" />
            {/* Subtle AI Landmark Indicators on arm */}
            <circle className="rehab-joint-node" cx="231" cy="140" r="4.5" fill="#FFFFFF" stroke="#7C3AED" strokeWidth="2" />
            <circle className="rehab-joint-node" cx="253" cy="153" r="4" fill="#FFFFFF" stroke="#2563EB" strokeWidth="2" />
            <circle className="rehab-joint-node" cx="279" cy="170" r="3.5" fill="#FFFFFF" stroke="#38BDF8" strokeWidth="2" />
          </g>
        </g>

        {/* PHYSIOTHERAPIST FIGURE (Right-Center) guiding & coaching */}
        <g className="rehab-physio-body">
          {/* Legs */}
          <path d="M402 206v62" stroke="#334155" strokeWidth="14" strokeLinecap="round" />
          <path d="M428 206v62" stroke="#1E293B" strokeWidth="14" strokeLinecap="round" />
          {/* Shoes */}
          <ellipse cx="398" cy="272" rx="12" ry="5" fill="#475569" />
          <ellipse cx="432" cy="272" rx="12" ry="5" fill="#334155" />

          {/* Scrub inner shirt */}
          <rect x="394" y="132" width="42" height="76" rx="14" fill="#DBEAFE" />
          {/* Clinician white coat */}
          <path
            d="M386 142c0-10 8-18 18-18h22c10 0 18 8 18 18v70c0 6-4 10-10 10h-38c-6 0-10-4-10-10v-70Z"
            fill="#FFFFFF"
            stroke="#CBD5E1"
            strokeWidth="2"
          />
          {/* Coat lapel / inner V */}
          <path d="M406 125l9 28 9-28" fill="#EFF6FF" stroke="#93C5FD" strokeWidth="1.5" strokeLinejoin="round" />
          {/* Stethoscope curve */}
          <path
            d="M403 128c-3 18 4 28 12 28 9 0 15-10 12-28"
            stroke="url(#purpleAccentGrad)"
            strokeWidth="2.6"
            strokeLinecap="round"
          />
          <circle cx="415" cy="160" r="3.8" fill="#7C3AED" />

          {/* Guiding left arm gently gesturing toward patient */}
          <g className="rehab-physio-hand">
            <path d="M390 144l-26 12" stroke="#FFFFFF" strokeWidth="12" strokeLinecap="round" />
            <path d="M390 144l-26 12" stroke="#CBD5E1" strokeWidth="1.5" strokeLinecap="round" opacity="0.6" />
            <path d="M364 156l-22 -7" stroke="#FDBA8C" strokeWidth="9.5" strokeLinecap="round" />
            <circle cx="340" cy="148" r="5.5" fill="#FDBA8C" />
          </g>

          {/* Right arm holding rehab tablet */}
          <path d="M439 144c8 14 7 28-4 34" stroke="#FFFFFF" strokeWidth="11" strokeLinecap="round" />
          <rect x="415" y="162" width="24" height="30" rx="4.5" transform="rotate(-10 415 162)" fill="#6366F1" />
          <rect x="419" y="166" width="16" height="19" rx="2.5" transform="rotate(-10 419 166)" fill="#EEF2FF" />

          {/* Head & friendly clinician expression */}
          <g className="rehab-physio-head">
            <rect x="409" y="110" width="12" height="16" rx="6" fill="#FDBA8C" />
            <circle cx="415" cy="92" r="20" fill="#FDBA8C" />
            <path
              d="M395 90c1-14 11-21 22-20 11 1 18 9 18 20-5-5-13-7-21-6-7 1-14 3-19 6Z"
              fill="#312E81"
            />
            <path d="M408 99c2.5 2.5 7 2.5 9.5 0" stroke="#9A3412" strokeWidth="1.8" strokeLinecap="round" />
          </g>
        </g>

        {/* Subtle motion guide arrow between physiotherapist and patient */}
        <path
          className="rehab-guide-wave"
          d="M294 146c12-10 26-10 38 0"
          stroke="#7C3AED"
          strokeWidth="2.2"
          strokeDasharray="4 4"
          strokeLinecap="round"
          opacity="0.7"
        />
      </svg>
    </div>
  );
};

export default RehabHeroAnimation;

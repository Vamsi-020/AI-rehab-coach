import React from 'react';
import Card from '../components/common/Card';
import Button from '../components/common/Button';
import PageHeader from '../components/common/PageHeader';
import Sidebar from '../components/common/Sidebar';
import {
  CheckCircleIcon,
  ActivityIcon,
  BarChartIcon,
  RefreshIcon,
  AlertCircleIcon,
} from '../components/common/Icons';

/**
 * SessionResultsPage Component.
 *
 * Phase 14: Displays structured session summary results upon routine completion or early exit.
 *
 * Clearly displays:
 * - SESSION COMPLETE (or SESSION CANCELLED)
 * - Repetitions completed vs target
 * - Movement Score (0–100)
 * - Elapsed Active Duration (MM:SS)
 * - Actionable Key Feedback
 * - Compliance / Non-diagnostic Disclaimer
 */
const SessionResultsPage = ({
  results,
  onNavigate,
  onRestart,
}) => {
  if (!results) {
    return (
      <div className="dashboard-layout">
        <Sidebar activePage="session" onNavigate={onNavigate} />
        <main className="dashboard-content">
          <Card style={{ maxWidth: 520, margin: '48px auto', textAlign: 'center', padding: 32 }}>
            <AlertCircleIcon size={36} style={{ color: 'var(--text-muted)', marginBottom: 12 }} />
            <h2 style={{ margin: '0 0 8px' }}>No Completed Session Results</h2>
            <p style={{ color: 'var(--text-muted)', marginBottom: 20 }}>
              Complete or exit an active AI exercise session to view your recorded repetition telemetry and movement summary.
            </p>
            <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap' }}>
              <Button variant="primary" onClick={() => onNavigate('exercises')}>
                Browse Exercises
              </Button>
              <Button variant="outline" onClick={() => onNavigate('progress')}>
                View Stored Progress
              </Button>
            </div>
          </Card>
        </main>
      </div>
    );
  }

  const data = results;
  const isCancelled = data.completion_status === 'CANCELLED';
  const hasMovementScore = typeof data.movement_score === 'number';

  return (
    <div className="dashboard-layout">
      <Sidebar activePage="session" onNavigate={onNavigate} role="patient" />

      <main className="dashboard-content">
        <PageHeader
          badge={isCancelled ? 'Session Exited Early' : 'Routine Summary'}
          title={isCancelled ? 'Session Cancelled' : 'Session Results'}
          description={`Comprehensive exercise performance overview for ${data.exercise_name}.`}
          action={
            <Button
              variant="outline"
              size="sm"
              icon={BarChartIcon}
              onClick={() => onNavigate('progress')}
            >
              View Progress
            </Button>
          }
        />

        <div style={{ maxWidth: 880, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 20 }}>
          {/* Main Success / Summary Banner */}
          <div
            style={{
              padding: '24px 28px',
              borderRadius: 'var(--radius-lg)',
              background: isCancelled
                ? 'linear-gradient(135deg, rgba(234, 179, 8, 0.12), rgba(234, 179, 8, 0.04))'
                : 'linear-gradient(135deg, rgba(34, 197, 94, 0.14), rgba(59, 130, 246, 0.08))',
              border: `1px solid ${isCancelled ? 'rgba(234, 179, 8, 0.3)' : 'rgba(34, 197, 94, 0.3)'}`,
              display: 'flex',
              alignItems: 'center',
              gap: 20,
            }}
          >
            <div
              style={{
                width: 56,
                height: 56,
                borderRadius: '50%',
                background: isCancelled ? 'rgba(234, 179, 8, 0.2)' : 'rgba(34, 197, 94, 0.2)',
                color: isCancelled ? '#eab308' : '#22c55e',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                flexShrink: 0,
              }}
            >
              {isCancelled ? <AlertCircleIcon size={32} /> : <CheckCircleIcon size={32} />}
            </div>

            <div style={{ flex: 1 }}>
              <div
                style={{
                  fontSize: '0.78rem',
                  fontWeight: 800,
                  letterSpacing: '0.08em',
                  textTransform: 'uppercase',
                  color: isCancelled ? '#eab308' : '#22c55e',
                  marginBottom: 4,
                }}
              >
                {isCancelled ? 'SESSION CANCELLED' : 'SESSION COMPLETE'}
              </div>
              <h2 style={{ fontSize: '1.6rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
                {isCancelled
                  ? 'Session Finished Early'
                  : data.no_movement_detected
                  ? 'Session Ended — No Movement Detected'
                  : 'Routine Completed'}
              </h2>
              <p style={{ margin: '4px 0 0 0', fontSize: '0.9rem', color: 'var(--text-muted)' }}>
                {isCancelled
                  ? 'Session cancelled before completion.'
                  : data.no_movement_detected
                  ? 'No completed repetitions or tracked joint movement were detected, so nothing was saved to your history.'
                  : data.is_offline
                  ? 'Database offline — your session telemetry was queued locally.'
                  : 'Your recorded repetition telemetry and available movement metrics have been saved.'}
              </p>
            </div>
          </div>

          {/* Three Key Telemetry Highlights */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
              gap: 16,
            }}
          >
            {/* 1. Repetitions */}
            <Card>
              <div style={{ textAlign: 'center', padding: '12px 0' }}>
                <div style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Repetitions
                </div>
                <div style={{ fontSize: '2.8rem', fontWeight: 800, color: 'var(--primary-600)', lineHeight: 1.1, marginTop: 8 }}>
                  {data.completed_reps}{' '}
                  <span style={{ fontSize: '1.3rem', color: 'var(--text-muted)', fontWeight: 500 }}>
                    / {data.target_reps} Reps
                  </span>
                </div>
                <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 6 }}>
                  {data.target_reps > 0 && (data.completed_sets ?? 0) >= (data.target_sets ?? 1) && data.completed_reps >= (data.total_target_reps ?? data.target_reps)
                    ? `Target Completed (${data.completed_sets ?? 1}/${data.target_sets ?? 1} sets)`
                    : data.target_reps > 0
                    ? `${data.completed_sets ?? 0}/${data.target_sets ?? 1} sets · ${data.completed_reps}/${data.total_target_reps ?? data.target_reps} total target reps`
                    : 'Repetitions Recorded'}
                </div>
              </div>
            </Card>

            {/* 2. Movement Score */}
            <Card>
              <div style={{ textAlign: 'center', padding: '12px 0' }}>
                <div style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Movement Score
                </div>
                <div style={{ fontSize: '2.8rem', fontWeight: 800, color: 'var(--primary-600)', lineHeight: 1.1, marginTop: 8 }}>
                  {hasMovementScore ? data.movement_score : '--'}{' '}
                  {hasMovementScore && (
                    <span style={{ fontSize: '1.3rem', color: 'var(--text-muted)', fontWeight: 500 }}>
                      / 100
                    </span>
                  )}
                </div>
                <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 6 }}>
                  {!hasMovementScore
                    ? 'Not evaluated (no scored reps)'
                    : data.movement_score >= 85
                    ? 'High Movement Control'
                    : 'Recorded Form Score'}
                </div>
              </div>
            </Card>

            {/* 3. Duration */}
            <Card>
              <div style={{ textAlign: 'center', padding: '12px 0' }}>
                <div style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Duration
                </div>
                <div style={{ fontSize: '2.8rem', fontWeight: 800, color: 'var(--primary-600)', lineHeight: 1.1, marginTop: 8 }}>
                  {data.duration}
                </div>
                <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 6 }}>
                  {data.peak_angle_degrees != null
                    ? `Measured Peak Angle: ${data.peak_angle_degrees}°`
                    : 'Peak Joint Angle: Unavailable'}
                </div>
              </div>
            </Card>
          </div>

          {/* Key Feedback Card */}
          <Card title="Key Feedback" subtitle="Biomechanical Insights & Form Guidance">
            <ul
              style={{
                margin: 0,
                paddingLeft: 20,
                display: 'flex',
                flexDirection: 'column',
                gap: 10,
                fontSize: '0.94rem',
                color: 'var(--text-body)',
                lineHeight: 1.5,
              }}
            >
              {data.key_feedback.map((msg, i) => (
                <li key={i} style={{ fontWeight: 500 }}>
                  {msg}
                </li>
              ))}
            </ul>

            {/* Session status note */}
            <div
              style={{
                marginTop: 16,
                padding: '12px 16px',
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-subtle)',
                fontSize: '0.86rem',
                color: 'var(--text-main)',
                fontStyle: 'italic',
                borderLeft: '3px solid var(--primary-600)',
              }}
            >
              {data.no_movement_detected
                ? 'No completed repetitions or tracked movement were measured in this session.'
                : isCancelled
                ? 'Session ended before all prescribed sets were finished. Only measured repetitions are recorded.'
                : 'Measured session metrics are stored for your physiotherapist to review.'}
            </div>
          </Card>

          {/* Action Dock */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '18px 24px',
              background: 'var(--bg-surface)',
              borderRadius: 'var(--radius-lg)',
              border: '1px solid var(--border-subtle)',
              flexWrap: 'wrap',
              gap: 12,
            }}
          >
            <div style={{ display: 'flex', gap: 10 }}>
              <Button
                variant="outline"
                size="md"
                onClick={() => onNavigate('exercises')}
              >
                Choose Another Exercise
              </Button>
              {onRestart && (
                <Button
                  variant="secondary"
                  size="md"
                  icon={RefreshIcon}
                  onClick={onRestart}
                >
                  Repeat Session
                </Button>
              )}
            </div>

            <Button
              variant="primary"
              size="md"
              icon={BarChartIcon}
              onClick={() => onNavigate('progress')}
            >
              View Progress Analytics
            </Button>
          </div>

          {/* Mandatory Clinical Disclaimer */}
          <div
            style={{
              textAlign: 'center',
              fontSize: '0.74rem',
              color: 'var(--text-muted)',
              lineHeight: 1.5,
              padding: '8px 16px',
            }}
          >
            {data.disclaimer}
          </div>
        </div>
      </main>
    </div>
  );
};

export default SessionResultsPage;

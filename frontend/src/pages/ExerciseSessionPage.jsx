import React, { useState, useCallback, useRef, useEffect } from 'react';
import {
  CheckCircleIcon,
  AlertCircleIcon,
  PauseIcon,
  PlayIcon,
  RefreshIcon,
  SparklesIcon,
  VolumeOnIcon,
  VolumeOffIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import Card from '../components/common/Card';
import PageHeader from '../components/common/PageHeader';
import Sidebar from '../components/common/Sidebar';
import { useAuth } from '../context/AuthContext';
import PoseCameraView from '../components/camera/PoseCameraView';
import { createSessionController, SESSION_STATES } from '../services/sessionController';
import { resolveSessionConfig } from '../services/exerciseDefinitions';
import {
  createVoiceGuidanceEngine,
  isSpeechSynthesisSupported,
} from '../services/voiceGuidanceService';

export { resolveSessionConfig };

const ExerciseSessionPage = ({ onNavigate, prescription = null }) => {
  const { isAuthenticated } = useAuth();
  const config = resolveSessionConfig(prescription);

  // If no exercise selected or unsupported slug, block cleanly instead of falling back to knee-flexion
  if (!config.valid) {
    return (
      <div className="dashboard-layout">
        <Sidebar activePage="session" onNavigate={onNavigate} />
        <main className="dashboard-content">
          <Card style={{ maxWidth: 560, margin: '48px auto', textAlign: 'center', padding: 32 }}>
            <AlertCircleIcon size={36} style={{ color: 'var(--warning-text, #d97706)', marginBottom: 12 }} />
            <h2 style={{ margin: '0 0 8px' }}>
              {config.reason === 'unsupported_exercise'
                ? 'Unsupported Exercise Definition'
                : config.reason === 'inactive_exercise'
                ? 'Exercise Currently Unavailable'
                : 'No Exercise Selected'}
            </h2>
            <p style={{ color: 'var(--text-muted)', marginBottom: 20 }}>
              {config.reason === 'unsupported_exercise'
                ? `The exercise "${config.exerciseName}" (${config.slug}) does not have a supported pose analysis definition yet.`
                : config.reason === 'inactive_exercise'
                ? `The exercise "${config.exerciseName}" is temporarily inactive and cannot start new sessions. Please select an active shoulder exercise from the library.`
                : 'Please choose an exercise from your Prescribed Routine or the Exercise Library before starting a live AI session.'}
            </p>
            <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap' }}>
              <Button variant="primary" onClick={() => onNavigate('exercises')}>
                Choose from Exercise Library
              </Button>
              <Button variant="outline" onClick={() => onNavigate('patient-dashboard')}>
                Back to Dashboard
              </Button>
            </div>
          </Card>
        </main>
      </div>
    );
  }

  return (
    <ActiveExerciseSession
      key={`${config.exerciseSlug}-${config.assignmentId || 'free'}`}
      config={config}
      onNavigate={onNavigate}
      isAuthenticated={isAuthenticated}
    />
  );
};

const ActiveExerciseSession = ({ config, onNavigate, isAuthenticated }) => {
  const {
    exerciseId,
    exerciseSlug,
    exerciseName,
    assignmentId,
    targetReps,
    targetSets,
    targetRomDegrees,
    targetHoldSeconds,
    clinicianNotes,
    affectedSide,
    techniqueTips,
    definition,
  } = config;

  const initialSide = (() => {
    const raw = String(affectedSide || '').trim().toLowerCase();
    if (raw === 'left' || raw === 'right') return raw;
    return null;
  })();

  const [selectedSide, setSelectedSide] = useState(initialSide);

  const controllerRef = useRef(null);
  const voiceEngineRef = useRef(null);
  const timerIntervalRef = useRef(null);
  const completedSetRepsRef = useRef(0);
  const advancingSetRef = useRef(false);
  const cameraStatusRef = useRef('starting');
  const isPausedRef = useRef(false);

  const [sessionTime, setSessionTime] = useState('00:00');
  const [isPaused, setIsPaused] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(false); // Default OFF
  const [voiceSupported] = useState(() => isSpeechSynthesisSupported());
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [currentSet, setCurrentSet] = useState(1);
  const [currentRepsInSet, setCurrentRepsInSet] = useState(0);
  const [totalRepsCompleted, setTotalRepsCompleted] = useState(0);
  const [setBannerMsg, setSetBannerMsg] = useState(null);
  const [resetKey, setResetKey] = useState(0);
  const [isSaving, setIsSaving] = useState(false);
  const [poseData, setPoseData] = useState({ landmarks: null, score: 0, isTracking: false, activeAngle: null });
  const [cameraStatus, setCameraStatus] = useState('starting');
  const [latestQuality, setLatestQuality] = useState(null);
  const [sessionQuality, setSessionQuality] = useState(null);
  const [realtimeFeedback, setRealtimeFeedback] = useState(null);

  useEffect(() => {
    cameraStatusRef.current = cameraStatus;
  }, [cameraStatus]);

  useEffect(() => {
    isPausedRef.current = isPaused;
  }, [isPaused]);

  useEffect(() => {
    const voiceEngine = createVoiceGuidanceEngine(exerciseSlug, {
      onSpeechStart: () => setIsSpeaking(true),
      onSpeechEnd: () => setIsSpeaking(false),
    });
    voiceEngineRef.current = voiceEngine;

    return () => {
      voiceEngine.dispose();
      if (voiceEngineRef.current === voiceEngine) {
        voiceEngineRef.current = null;
      }
    };
  }, [exerciseSlug]);

  const handleToggleVoiceGuidance = useCallback(() => {
    const next = !voiceEnabled;
    setVoiceEnabled(next);
    const engine = voiceEngineRef.current;
    if (engine) {
      engine.setEnabled(next, {
        announceOnEnable: next && !isPausedRef.current,
      });
    }
    if (!next) {
      setIsSpeaking(false);
    }
  }, [voiceEnabled]);

  useEffect(() => {
    const ctrl = createSessionController({
      exerciseId,
      exerciseSlug,
      exerciseName,
      assignmentId,
      targetReps,
      targetSets,
      currentSet: 1,
    });
    controllerRef.current = ctrl;
    ctrl.start();

    timerIntervalRef.current = setInterval(() => {
      const c = controllerRef.current;
      if (c && c.status === SESSION_STATES.ACTIVE) {
        setSessionTime(c.formatDuration(c.getActiveDurationSec()));
      }
    }, 1000);

    return () => {
      clearInterval(timerIntervalRef.current);
    };
  }, [exerciseId, exerciseSlug, exerciseName, assignmentId, targetReps, targetSets]);

  const triggerSetAdvance = useCallback(() => {
    const ctrl = controllerRef.current;
    if (!ctrl || advancingSetRef.current) return;
    if (ctrl.currentSet >= targetSets) return;

    advancingSetRef.current = true;
    const prevSet = ctrl.currentSet;
    const accumulated = completedSetRepsRef.current + currentRepsInSet;
    completedSetRepsRef.current = accumulated;

    const advanced = ctrl.advanceSet(accumulated);
    if (advanced) {
      voiceEngineRef.current?.announceSetCompleted(prevSet);
      voiceEngineRef.current?.resetForNewSet();
      setCurrentSet(ctrl.currentSet);
      setCurrentRepsInSet(0);
      setResetKey((prev) => prev + 1);
      setSetBannerMsg(`Set ${prevSet} complete! Now on Set ${ctrl.currentSet} of ${targetSets}.`);
      setTimeout(() => setSetBannerMsg(null), 4000);
    }
    advancingSetRef.current = false;
  }, [currentRepsInSet, targetSets]);

  const handlePoseDetected = useCallback(
    (data) => {
      setPoseData(data);

      const repsInSet = typeof data?.repCount === 'number' ? data.repCount : null;
      const ctrl = controllerRef.current;
      const cumulativeReps =
        repsInSet !== null ? completedSetRepsRef.current + repsInSet : undefined;

      if (repsInSet !== null) {
        setCurrentRepsInSet(repsInSet);
        setTotalRepsCompleted(completedSetRepsRef.current + repsInSet);
      }
      if (data?.qualityData) {
        setLatestQuality(data.qualityData);
      }
      if (data?.sessionQuality) {
        setSessionQuality(data.sessionQuality);
      }
      if (data?.feedbackData) {
        setRealtimeFeedback(data.feedbackData);
      }

      const activeAngle = data?.activeAngle?.isValid ? data.activeAngle.angle : null;

      if (ctrl) {
        ctrl.updateTelemetry({
          repCount: repsInSet ?? undefined,
          totalRepCount: cumulativeReps,
          activeAngle: typeof activeAngle === 'number' ? activeAngle : undefined,
          qualityData: data?.qualityData,
          sessionQuality: data?.sessionQuality,
          feedbackData: data?.feedbackData,
          postureAlert: data?.analysis?.postureAlert || null,
        });

        const activeSetNumber = ctrl.currentSet;
        voiceEngineRef.current?.processFrame({
          isPaused: isPausedRef.current,
          cameraStatus: cameraStatusRef.current,
          isTracking: Boolean(data?.isTracking),
          analysis: data?.analysis || null,
          repData: data?.repData || null,
          currentSet: activeSetNumber,
          targetReps,
        });

        if (
          repsInSet !== null &&
          repsInSet >= targetReps &&
          ctrl.currentSet < targetSets &&
          !advancingSetRef.current
        ) {
          advancingSetRef.current = true;
          const finishedSet = ctrl.currentSet;
          const totalAfterSet = completedSetRepsRef.current + repsInSet;
          completedSetRepsRef.current = totalAfterSet;
          ctrl.advanceSet(totalAfterSet);
          voiceEngineRef.current?.resetForNewSet();
          setCurrentSet(ctrl.currentSet);
          setCurrentRepsInSet(0);
          setResetKey((prev) => prev + 1);
          setSetBannerMsg(
            `Set ${finishedSet} complete (${targetReps}/${targetReps} reps)! Moving to Set ${ctrl.currentSet} of ${targetSets}.`
          );
          setTimeout(() => setSetBannerMsg(null), 4500);
          setTimeout(() => {
            advancingSetRef.current = false;
          }, 250);
        }
      }
    },
    [targetReps, targetSets]
  );

  const handlePauseResume = useCallback(() => {
    const ctrl = controllerRef.current;
    if (!ctrl) return;
    if (isPaused) {
      ctrl.resume();
      voiceEngineRef.current?.resetFrameStreaks();
      setIsPaused(false);
    } else {
      ctrl.pause();
      voiceEngineRef.current?.stop();
      setIsPaused(true);
    }
  }, [isPaused]);

  const handleResetSet = useCallback(() => {
    voiceEngineRef.current?.stop();
    voiceEngineRef.current?.resetForNewSet();
    setCurrentRepsInSet(0);
    setTotalRepsCompleted(completedSetRepsRef.current);
    setLatestQuality(null);
    setRealtimeFeedback(null);
    setResetKey((prev) => prev + 1);
    if (isPaused && controllerRef.current) {
      controllerRef.current.resume();
      setIsPaused(false);
    }
  }, [isPaused]);

  const handleCompleteRoutine = async () => {
    if (isSaving) return;
    const ctrl = controllerRef.current;
    if (!ctrl) return;

    voiceEngineRef.current?.stop();
    setIsSaving(true);
    clearInterval(timerIntervalRef.current);

    try {
      const results = await ctrl.complete({ isAuthenticated });
      onNavigate('session-results', results);
    } catch (err) {
      console.warn('Session completion fallback:', err.message);
      const fallbackResults = ctrl.buildSessionResults(SESSION_STATES.COMPLETED);
      onNavigate('session-results', fallbackResults);
    } finally {
      setIsSaving(false);
    }
  };

  const handleExitSession = useCallback(() => {
    voiceEngineRef.current?.stop();
    clearInterval(timerIntervalRef.current);
    if (controllerRef.current) {
      controllerRef.current.cancel();
    }
    onNavigate('exercises');
  }, [onNavigate]);

  const supportsSideSelection = Boolean(definition?.sideRequiredLandmarks);
  const activeJointLabel =
    poseData?.activeAngle?.isValid && poseData.activeAngle.name
      ? `${poseData.activeAngle.name}: ${poseData.activeAngle.angle}°`
      : null;

  return (
    <div className="dashboard-layout">
      <Sidebar activePage="session" onNavigate={onNavigate} />

      <main className="dashboard-content">
        <PageHeader
          badge={assignmentId ? 'Prescribed AI Session' : 'Live AI Coaching Session'}
          title={exerciseName}
          description={`${targetSets} sets × ${targetReps} reps${
            targetRomDegrees ? ` • Target Angle: ${targetRomDegrees}°` : ''
          }`}
          action={
            <Button variant="outline" size="sm" onClick={handleExitSession}>
              Exit Session
            </Button>
          }
        />

        {clinicianNotes && (
          <div
            id="clinician-instructions-banner"
            style={{
              margin: '0 0 16px',
              padding: '14px 18px',
              background: 'var(--primary-50, #eff6ff)',
              border: '1px solid var(--primary-200, #bfdbfe)',
              borderLeft: '4px solid var(--primary-500, #3b82f6)',
              borderRadius: 'var(--radius-md)',
              display: 'flex',
              gap: 12,
              alignItems: 'flex-start',
            }}
          >
            <SparklesIcon size={18} style={{ color: 'var(--primary-600)', flexShrink: 0, marginTop: 2 }} />
            <div>
              <div style={{ fontSize: '0.73rem', fontWeight: 800, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'var(--primary-600)', marginBottom: 4 }}>
                Clinician Instructions
              </div>
              <div style={{ fontSize: '0.88rem', color: 'var(--text-main)', lineHeight: 1.5 }}>
                {clinicianNotes}
              </div>
            </div>
          </div>
        )}

        {setBannerMsg && (
          <div
            style={{
              margin: '0 0 16px',
              padding: '12px 16px',
              borderRadius: 'var(--radius-md)',
              background: 'rgba(16, 185, 129, 0.12)',
              border: '1px solid rgba(16, 185, 129, 0.3)',
              color: '#059669',
              fontWeight: 600,
              fontSize: '0.9rem',
            }}
          >
            {setBannerMsg}
          </div>
        )}

        <div className="session-container">
          <div>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 12,
                flexWrap: 'wrap',
                marginBottom: 12,
              }}
            >
              {supportsSideSelection ? (
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--text-muted)' }}>
                    Active Side:
                  </span>
                  <div style={{ display: 'inline-flex', borderRadius: 'var(--radius-sm)', background: 'var(--bg-card)', border: '1px solid var(--border-light)', padding: 2 }}>
                    {[
                      { key: 'left', label: 'Left' },
                      { key: 'right', label: 'Right' },
                      { key: null, label: 'Auto' },
                    ].map((opt) => {
                      const isSelected = selectedSide === opt.key;
                      return (
                        <button
                          key={opt.label}
                          type="button"
                          onClick={() => setSelectedSide(opt.key)}
                          style={{
                            padding: '4px 12px',
                            fontSize: '0.78rem',
                            fontWeight: isSelected ? 700 : 500,
                            borderRadius: 4,
                            border: 'none',
                            background: isSelected ? 'var(--primary-600)' : 'transparent',
                            color: isSelected ? '#ffffff' : 'var(--text-main)',
                            cursor: 'pointer',
                          }}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div />
              )}

              {/* Accessible AI Voice Guidance Switch (Default OFF) */}
              <div
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 10,
                  padding: '6px 12px',
                  borderRadius: 'var(--radius-md)',
                  background: voiceEnabled ? 'var(--primary-50, #eff6ff)' : 'var(--bg-card)',
                  border: `1px solid ${voiceEnabled ? 'var(--primary-300, #93c5fd)' : 'var(--border-light)'}`,
                }}
              >
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: '0.8rem', fontWeight: 600, color: 'var(--text-main)' }}>
                  {voiceEnabled ? (
                    <VolumeOnIcon size={16} style={{ color: 'var(--primary-600)' }} />
                  ) : (
                    <VolumeOffIcon size={16} style={{ color: 'var(--text-muted)' }} />
                  )}
                  <span>AI Voice Guidance</span>
                </span>

                {voiceSupported ? (
                  <button
                    id="ai-voice-guidance-toggle"
                    type="button"
                    role="switch"
                    aria-checked={voiceEnabled}
                    aria-label="AI Voice Guidance"
                    onClick={handleToggleVoiceGuidance}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                      padding: '4px 10px',
                      borderRadius: '9999px',
                      border: 'none',
                      cursor: 'pointer',
                      fontSize: '0.74rem',
                      fontWeight: 700,
                      letterSpacing: '0.04em',
                      background: voiceEnabled ? 'var(--primary-600)' : 'var(--bg-subtle, #e2e8f0)',
                      color: voiceEnabled ? '#ffffff' : 'var(--text-muted)',
                    }}
                  >
                    <span>{voiceEnabled ? 'ON' : 'OFF'}</span>
                    {voiceEnabled && isSpeaking && (
                      <span aria-hidden="true" style={{ fontSize: '0.68rem', opacity: 0.9 }}>
                        • Speaking
                      </span>
                    )}
                  </button>
                ) : (
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 500 }}>
                    OFF (Speech unavailable in this browser)
                  </span>
                )}
              </div>
            </div>

            <PoseCameraView
              onPoseDetected={handlePoseDetected}
              onStatusChange={setCameraStatus}
              isPaused={isPaused}
              exerciseId={exerciseSlug}
              resetKey={resetKey}
              selectedSide={selectedSide}
            />

            {/* Real-Time Live Coaching Feedback Banner */}
            <div
              className="coaching-banner"
              style={{
                borderLeft:
                  realtimeFeedback?.severity === 'CRITICAL'
                    ? '4px solid #ef4444'
                    : realtimeFeedback?.severity === 'WARNING'
                    ? '4px solid #eab308'
                    : '4px solid #22c55e',
                transition: 'border-color 0.2s ease',
              }}
            >
              {realtimeFeedback?.severity === 'CRITICAL' || realtimeFeedback?.severity === 'WARNING' ? (
                <AlertCircleIcon
                  size={26}
                  style={{
                    color: realtimeFeedback?.severity === 'CRITICAL' ? '#ef4444' : '#eab308',
                    flexShrink: 0,
                  }}
                />
              ) : (
                <CheckCircleIcon size={26} style={{ color: '#22c55e', flexShrink: 0 }} />
              )}
              <div style={{ flex: 1 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 2, flexWrap: 'wrap' }}>
                  <span
                    style={{
                      fontSize: '0.68rem',
                      fontWeight: 800,
                      letterSpacing: '0.08em',
                      textTransform: 'uppercase',
                      color:
                        realtimeFeedback?.severity === 'CRITICAL'
                          ? '#ef4444'
                          : realtimeFeedback?.severity === 'WARNING'
                          ? '#eab308'
                          : 'var(--primary-600)',
                    }}
                  >
                    REAL-TIME FEEDBACK
                  </span>
                  {activeJointLabel && (
                    <span style={{ fontSize: '0.72rem', fontWeight: 700, color: 'var(--primary-700)' }}>
                      • {activeJointLabel}
                    </span>
                  )}
                </div>
                <div style={{ fontWeight: 700, fontSize: '1.05rem', color: 'var(--text-main)' }}>
                  {realtimeFeedback?.message || definition.feedbackRules?.start || 'Position body to begin exercise.'}
                </div>
                <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 2 }}>
                  {isPaused
                    ? 'Session is paused. Click Resume to continue.'
                    : poseData.isTracking
                    ? `State: ${poseData.analysis?.state || 'ACTIVE'} • Set ${currentSet}/${targetSets} • Total Reps: ${totalRepsCompleted}`
                    : `Camera status: ${cameraStatus} — place yourself clearly in view.`}
                </div>
              </div>
            </div>

            {/* Session Controls Dock */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '16px 20px',
                background: 'var(--bg-surface)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-lg)',
                marginTop: 16,
                flexWrap: 'wrap',
                gap: 12,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
                <div>
                  <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', fontWeight: 600, letterSpacing: '0.06em', textTransform: 'uppercase' }}>
                    Duration
                  </div>
                  <div style={{ fontSize: '1.4rem', fontWeight: 800, color: 'var(--text-main)', letterSpacing: '0.04em' }}>
                    {sessionTime}
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <Button
                    variant={isPaused ? 'success' : 'secondary'}
                    size="md"
                    icon={isPaused ? PlayIcon : PauseIcon}
                    onClick={handlePauseResume}
                  >
                    {isPaused ? 'Resume' : 'Pause'}
                  </Button>
                  <Button variant="outline" size="md" icon={RefreshIcon} onClick={handleResetSet}>
                    Reset Current Set
                  </Button>
                </div>
              </div>

              <Button
                id="complete-routine-btn"
                variant="primary"
                size="md"
                disabled={isSaving}
                onClick={handleCompleteRoutine}
              >
                {isSaving ? 'Saving Session...' : 'Complete Routine'}
              </Button>
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <Card title="Session Progress" subtitle={`Set ${currentSet} of ${targetSets}`}>
              <div style={{ textAlign: 'center', padding: '12px 0' }}>
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: '0.88rem',
                    fontWeight: 600,
                    color: 'var(--primary-600)',
                    background: 'rgba(59, 130, 246, 0.08)',
                    padding: '4px 12px',
                    borderRadius: '9999px',
                    marginBottom: 10,
                  }}
                >
                  Total Reps: {totalRepsCompleted}
                </div>
                <div style={{ fontSize: '3.2rem', fontWeight: 800, color: 'var(--primary-600)', lineHeight: 1 }}>
                  {currentRepsInSet}{' '}
                  <span style={{ fontSize: '1.4rem', color: 'var(--text-muted)', fontWeight: 500 }}>
                    / {targetReps}
                  </span>
                </div>
                <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginTop: 6 }}>
                  Reps Completed in Set {currentSet}
                </div>

                <div className="progress-bar-container" style={{ height: 10, marginTop: 16 }}>
                  <div
                    className="progress-bar-fill"
                    style={{ width: `${Math.min(100, (currentRepsInSet / targetReps) * 100)}%` }}
                  />
                </div>

                {currentSet < targetSets && (
                  <div style={{ marginTop: 14 }}>
                    <Button variant="outline" size="sm" onClick={triggerSetAdvance}>
                      Complete Set {currentSet} &amp; Start Set {currentSet + 1}
                    </Button>
                  </div>
                )}
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: '1fr 1fr',
                  gap: 8,
                  marginTop: 16,
                  paddingTop: 16,
                  borderTop: '1px solid var(--border-subtle)',
                  textAlign: 'center',
                }}
              >
                <div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Target ROM</div>
                  <div style={{ fontSize: '1.1rem', fontWeight: 700, color: 'var(--text-main)' }}>
                    {targetRomDegrees != null ? `${targetRomDegrees}°` : '--'}
                  </div>
                </div>
                <div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Target Hold</div>
                  <div style={{ fontSize: '1.1rem', fontWeight: 700, color: 'var(--text-main)' }}>
                    {targetHoldSeconds != null ? `${targetHoldSeconds}s` : 'Controlled'}
                  </div>
                </div>
              </div>
            </Card>

            <Card
              title="Movement Quality"
              subtitle={latestQuality ? `Repetition ${latestQuality.rep_number} Assessment` : 'Application-defined Metric'}
            >
              <div style={{ textAlign: 'center', padding: '6px 0' }}>
                <div style={{ fontSize: '2.8rem', fontWeight: 800, color: 'var(--primary-600)', lineHeight: 1 }}>
                  {latestQuality ? latestQuality.score : sessionQuality?.score ? sessionQuality.score : '--'}{' '}
                  {(latestQuality || sessionQuality?.score) && (
                    <span style={{ fontSize: '1.2rem', color: 'var(--text-muted)', fontWeight: 500 }}>/ 100</span>
                  )}
                </div>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: 4 }}>
                  {latestQuality ? 'Latest Repetition Score' : 'Complete a rep to evaluate quality'}
                </div>

                {latestQuality && (
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(3, 1fr)',
                      gap: 6,
                      marginTop: 12,
                      padding: '8px',
                      background: 'var(--bg-subtle)',
                      borderRadius: 'var(--radius-md)',
                      fontSize: '0.74rem',
                      textAlign: 'center',
                    }}
                  >
                    <div>
                      <div style={{ color: 'var(--text-muted)' }}>ROM (30%)</div>
                      <div style={{ fontWeight: 700, color: 'var(--text-main)', fontSize: '0.92rem' }}>
                        {latestQuality.range_of_motion_score}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: 'var(--text-muted)' }}>Posture (25%)</div>
                      <div style={{ fontWeight: 700, color: 'var(--text-main)', fontSize: '0.92rem' }}>
                        {latestQuality.posture_score}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: 'var(--text-muted)' }}>Consistency (20%)</div>
                      <div style={{ fontWeight: 700, color: 'var(--text-main)', fontSize: '0.92rem' }}>
                        {latestQuality.consistency_score}
                      </div>
                    </div>
                    <div>
                      <div style={{ color: 'var(--text-muted)' }}>Speed (15%)</div>
                      <div style={{ fontWeight: 700, color: 'var(--text-main)', fontSize: '0.92rem' }}>
                        {latestQuality.speed_score}
                      </div>
                    </div>
                    <div style={{ gridColumn: 'span 2' }}>
                      <div style={{ color: 'var(--text-muted)' }}>Completion (10%)</div>
                      <div style={{ fontWeight: 700, color: 'var(--text-main)', fontSize: '0.92rem' }}>
                        {latestQuality.completion_score}
                      </div>
                    </div>
                  </div>
                )}

                <div style={{ textAlign: 'left', marginTop: 12 }}>
                  <div style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--text-muted)', marginBottom: 4 }}>
                    Feedback:
                  </div>
                  <ul style={{ margin: 0, paddingLeft: 18, fontSize: '0.82rem', color: 'var(--text-body)', lineHeight: 1.5 }}>
                    {(latestQuality?.feedback?.length
                      ? latestQuality.feedback
                      : ['Maintain steady pacing and controlled range of motion.']
                    ).map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>

                <div
                  style={{
                    marginTop: 12,
                    paddingTop: 8,
                    borderTop: '1px solid var(--border-subtle)',
                    fontSize: '0.68rem',
                    color: 'var(--text-muted)',
                    lineHeight: 1.4,
                    textAlign: 'center',
                    fontStyle: 'italic',
                  }}
                >
                  Application-defined movement-quality metric. Not a medical diagnosis or clinical recovery score.
                </div>
              </div>
            </Card>

            <Card title="Technique Checklist" subtitle={`${exerciseName} Guidance`}>
              {techniqueTips.length === 0 ? (
                <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                  Follow controlled movement range and posture cues.
                </p>
              ) : (
                <ul style={{ paddingLeft: 18, margin: 0, fontSize: '0.86rem', color: 'var(--text-body)', lineHeight: 1.6 }}>
                  {techniqueTips.map((tip, idx) => (
                    <li key={idx} style={{ marginBottom: idx < techniqueTips.length - 1 ? 8 : 0 }}>
                      {tip}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </div>
      </main>
    </div>
  );
};

export default ExerciseSessionPage;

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
  MicIcon,
  MicOffIcon,
  MaximizeIcon,
  MinimizeIcon,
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
  getVoiceAvailability,
  isSpeechSynthesisSupported,
} from '../services/voiceGuidanceService';
import {
  BILINGUAL_GENERAL_CUES,
  BILINGUAL_EXERCISE_CUES,
  buildConversationalResponse,
} from '../services/bilingualCoachContent';
import {
  VOICE_COMMANDS,
  RECOGNITION_STATUS,
  createVoiceCommandListener,
  isSpeechRecognitionSupported,
} from '../services/speechRecognitionService';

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
    exerciseIsActive,
    catalogDoc,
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
  const layoutRef = useRef(null);
  const voiceEngineRef = useRef(null);
  const listenerRef = useRef(null);
  const timerIntervalRef = useRef(null);
  const completedSetRepsRef = useRef(0);
  const advancingSetRef = useRef(false);
  const cameraStatusRef = useRef('starting');
  const isPausedRef = useRef(false);
  const safetyPauseReasonRef = useRef(null);
  const currentSetRef = useRef(1);
  const currentRepsRef = useRef(0);
  const coachLangModeRef = useRef('auto');
  const latestPostureAlertRef = useRef(null);
  const prescriptionInstructionsRef = useRef('');

  const [sessionTime, setSessionTime] = useState('00:00');
  const [isScreenExpanded, setIsScreenExpanded] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [safetyPauseReason, setSafetyPauseReason] = useState(null); // null | 'pain'
  const [voiceEnabled, setVoiceEnabled] = useState(false); // Default OFF
  const [voiceSupported] = useState(() => isSpeechSynthesisSupported());
  const [voiceAvailability, setVoiceAvailability] = useState(() => getVoiceAvailability());
  const [coachLanguageMode, setCoachLanguageMode] = useState('auto'); // 'en' | 'te' | 'auto'
  const [voiceRate, setVoiceRate] = useState(0.96);
  const [voiceVolume, setVoiceVolume] = useState(1.0);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [speechRecSupported] = useState(() => isSpeechRecognitionSupported());
  const [micEnabled, setMicEnabled] = useState(false);
  const [recognitionStatus, setRecognitionStatus] = useState(() =>
    isSpeechRecognitionSupported() ? RECOGNITION_STATUS.IDLE : RECOGNITION_STATUS.UNSUPPORTED
  );
  const [recognitionError, setRecognitionError] = useState(null);
  const [lastCaption, setLastCaption] = useState(null);
  const [lastHeardTranscript, setLastHeardTranscript] = useState('');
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
    safetyPauseReasonRef.current = safetyPauseReason;
  }, [safetyPauseReason]);

  useEffect(() => {
    currentSetRef.current = currentSet;
  }, [currentSet]);

  useEffect(() => {
    currentRepsRef.current = currentRepsInSet;
  }, [currentRepsInSet]);

  useEffect(() => {
    coachLangModeRef.current = coachLanguageMode;
  }, [coachLanguageMode]);

  useEffect(() => {
    prescriptionInstructionsRef.current = clinicianNotes || definition?.description || '';
  }, [clinicianNotes, definition?.description]);

  useEffect(() => {
    const voiceEngine = createVoiceGuidanceEngine(exerciseSlug, {
      exerciseIsActive,
      catalogDoc,
      languageMode: coachLangModeRef.current,
      onSpeechStart: () => {
        setIsSpeaking(true);
        listenerRef.current?.pauseForTts();
      },
      onSpeechEnd: () => {
        setIsSpeaking(false);
        listenerRef.current?.resumeAfterTts();
      },
      onCaption: (caption) => {
        setLastCaption(caption);
      },
      onAvailabilityChange: (avail) => {
        setVoiceAvailability(avail);
      },
    });
    voiceEngineRef.current = voiceEngine;

    return () => {
      voiceEngine.dispose();
      if (voiceEngineRef.current === voiceEngine) {
        voiceEngineRef.current = null;
      }
    };
  }, [exerciseSlug, exerciseIsActive, catalogDoc]);

  const emitCoachReply = useCallback(
    (teOrEnText, englishFallbackText, lang, { isSafety = false } = {}) => {
      setLastCaption({
        text: teOrEnText,
        spokenText: englishFallbackText,
        lang,
        fallback: lang === 'te' && !voiceAvailability.teAvailable,
        fallbackReason: lang === 'te' && !voiceAvailability.teAvailable ? 'telugu_voice_unavailable' : null,
      });

      const engine = voiceEngineRef.current;
      if (!engine || !engine.enabled) return;
      if (isSafety) {
        engine.speakSafetyAlert(teOrEnText, {
          lang,
          englishFallback: englishFallbackText,
        });
      } else {
        engine.speakCommandResponse(teOrEnText, {
          lang,
          englishFallback: englishFallbackText,
          rememberAsInstruction: false,
        });
      }
    },
    [voiceAvailability.teAvailable]
  );

  const handleTriggerPainSafetyLock = useCallback(
    (langOverride = null) => {
      const resolvedLang =
        langOverride ||
        (coachLangModeRef.current === 'te'
          ? 'te'
          : coachLangModeRef.current === 'en'
          ? 'en'
          : voiceEngineRef.current?.resolvedLanguage || 'en');

      controllerRef.current?.pause();
      setIsPaused(true);
      setSafetyPauseReason('pain');
      voiceEngineRef.current?.stop();

      const msg = BILINGUAL_GENERAL_CUES[resolvedLang]?.painPause || BILINGUAL_GENERAL_CUES.en.painPause;
      emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.painPause, resolvedLang, { isSafety: true });
    },
    [emitCoachReply]
  );

  const handleVoiceCommand = useCallback(
    (parsed) => {
      if (!parsed || !parsed.transcript) return;
      setLastHeardTranscript(parsed.transcript);

      const engine = voiceEngineRef.current;
      if (coachLangModeRef.current === 'auto' && parsed.detectedLang) {
        engine?.setDetectedLanguage(parsed.detectedLang);
      }

      const activeLang =
        coachLangModeRef.current === 'te'
          ? 'te'
          : coachLangModeRef.current === 'en'
          ? 'en'
          : parsed.detectedLang || engine?.resolvedLanguage || 'en';

      switch (parsed.command) {
        case VOICE_COMMANDS.PAIN_ALERT:
          handleTriggerPainSafetyLock(activeLang);
          break;

        case VOICE_COMMANDS.PAUSE_EXERCISE:
        case VOICE_COMMANDS.REST_REQUEST: {
          controllerRef.current?.pause();
          setIsPaused(true);
          engine?.stop();
          const msg = BILINGUAL_GENERAL_CUES[activeLang]?.paused || BILINGUAL_GENERAL_CUES.en.paused;
          emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.paused, activeLang);
          break;
        }

        case VOICE_COMMANDS.STOP_EXERCISE: {
          controllerRef.current?.pause();
          setIsPaused(true);
          engine?.stop();
          const msg = BILINGUAL_GENERAL_CUES[activeLang]?.stopped || BILINGUAL_GENERAL_CUES.en.stopped;
          emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.stopped, activeLang);
          break;
        }

        case VOICE_COMMANDS.RESUME_EXERCISE:
        case VOICE_COMMANDS.START_EXERCISE: {
          if (safetyPauseReasonRef.current === 'pain') {
            const msg =
              BILINGUAL_GENERAL_CUES[activeLang]?.painResumeConfirmRequired ||
              BILINGUAL_GENERAL_CUES.en.painResumeConfirmRequired;
            emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.painResumeConfirmRequired, activeLang, { isSafety: true });
            break;
          }
          controllerRef.current?.resume();
          engine?.resetFrameStreaks();
          setIsPaused(false);
          const msg = BILINGUAL_GENERAL_CUES[activeLang]?.resumed || BILINGUAL_GENERAL_CUES.en.resumed;
          emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.resumed, activeLang);
          break;
        }

        case VOICE_COMMANDS.SWITCH_TO_TELUGU: {
          setCoachLanguageMode('te');
          engine?.setLanguageMode('te');
          listenerRef.current?.setLanguageMode('te');
          const msg = BILINGUAL_GENERAL_CUES.te.switchedToTelugu;
          emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.switchedToTelugu, 'te');
          break;
        }

        case VOICE_COMMANDS.SWITCH_TO_ENGLISH: {
          setCoachLanguageMode('en');
          engine?.setLanguageMode('en');
          listenerRef.current?.setLanguageMode('en');
          const msg = BILINGUAL_GENERAL_CUES.en.switchedToEnglish;
          emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.switchedToEnglish, 'en');
          break;
        }

        case VOICE_COMMANDS.REPEAT_INSTRUCTION: {
          const fallbackPrepare =
            BILINGUAL_EXERCISE_CUES[exerciseSlug]?.[activeLang]?.prepare ||
            definition?.feedbackRules?.start ||
            'Follow one slow movement cue at a time.';
          const enPrepare =
            BILINGUAL_EXERCISE_CUES[exerciseSlug]?.en?.prepare ||
            definition?.feedbackRules?.start ||
            'Follow one slow movement cue at a time.';
          const didSpeak = engine?.enabled ? engine.repeatLastInstruction() : false;
          if (!didSpeak) {
            emitCoachReply(fallbackPrepare, enPrepare, activeLang);
          }
          break;
        }

        case VOICE_COMMANDS.REPS_REMAINING:
        case VOICE_COMMANDS.EXPLAIN_EXERCISE:
        case VOICE_COMMANDS.WHEN_TO_REST: {
          const ctx = {
            exerciseSlug,
            exerciseName,
            targetReps,
            currentRepsInSet: currentRepsRef.current,
            currentSet: currentSetRef.current,
            targetSets,
            clinicianNotes: prescriptionInstructionsRef.current,
            postureAlert: latestPostureAlertRef.current,
          };
          const replyText = buildConversationalResponse(parsed.command, ctx, activeLang);
          const enFallback = buildConversationalResponse(parsed.command, ctx, 'en');
          emitCoachReply(replyText, enFallback, activeLang);
          break;
        }

        default: {
          const unknownMsg =
            BILINGUAL_GENERAL_CUES[activeLang]?.unknownCommand || BILINGUAL_GENERAL_CUES.en.unknownCommand;
          emitCoachReply(unknownMsg, BILINGUAL_GENERAL_CUES.en.unknownCommand, activeLang);
          break;
        }
      }
    },
    [definition?.feedbackRules?.start, emitCoachReply, exerciseName, exerciseSlug, handleTriggerPainSafetyLock, targetReps, targetSets]
  );

  useEffect(() => {
    const listener = createVoiceCommandListener({
      languageMode: coachLangModeRef.current,
      onCommand: handleVoiceCommand,
      onStatusChange: ({ status, error }) => {
        setRecognitionStatus(status);
        setRecognitionError(error || null);
        if (status === RECOGNITION_STATUS.PERMISSION_DENIED || status === RECOGNITION_STATUS.UNSUPPORTED) {
          setMicEnabled(false);
        }
      },
      onError: ({ message }) => {
        if (message) setRecognitionError(message);
      },
    });
    listenerRef.current = listener;

    return () => {
      listener.dispose();
      if (listenerRef.current === listener) {
        listenerRef.current = null;
      }
    };
  }, [handleVoiceCommand]);

  const handleToggleVoiceGuidance = useCallback(() => {
    const next = !voiceEnabled;
    setVoiceEnabled(next);
    const engine = voiceEngineRef.current;
    if (engine) {
      engine.setEnabled(next, {
        announceOnEnable: next && !isPausedRef.current && !safetyPauseReasonRef.current,
      });
    }
    if (!next) {
      setIsSpeaking(false);
    }
  }, [voiceEnabled]);

  const handleChangeLanguageMode = useCallback((mode) => {
    setCoachLanguageMode(mode);
    const engine = voiceEngineRef.current;
    const resolved = engine?.setLanguageMode(mode) || (mode === 'te' ? 'te' : 'en');
    listenerRef.current?.setLanguageMode(mode);
    if (engine) {
      setVoiceAvailability(engine.getAvailability());
    }
    if (engine?.enabled && (mode === 'te' || mode === 'en')) {
      const msg =
        mode === 'te'
          ? BILINGUAL_GENERAL_CUES.te.switchedToTelugu
          : BILINGUAL_GENERAL_CUES.en.switchedToEnglish;
      const enFallback =
        mode === 'te'
          ? BILINGUAL_GENERAL_CUES.en.switchedToTelugu
          : BILINGUAL_GENERAL_CUES.en.switchedToEnglish;
      emitCoachReply(msg, enFallback, resolved);
    }
  }, [emitCoachReply]);

  const handleToggleMic = useCallback(() => {
    const listener = listenerRef.current;
    if (!listener) return;
    if (micEnabled) {
      listener.stop();
      setMicEnabled(false);
      setRecognitionError(null);
    } else {
      const started = listener.start();
      setMicEnabled(Boolean(started));
    }
  }, [micEnabled]);

  const handleRepeatInstruction = useCallback(() => {
    const engine = voiceEngineRef.current;
    const lang = engine?.resolvedLanguage || (coachLanguageMode === 'te' ? 'te' : 'en');
    const prepareText =
      BILINGUAL_EXERCISE_CUES[exerciseSlug]?.[lang]?.prepare ||
      definition?.feedbackRules?.start ||
      'Follow one slow movement cue at a time.';
    const enPrepare =
      BILINGUAL_EXERCISE_CUES[exerciseSlug]?.en?.prepare ||
      definition?.feedbackRules?.start ||
      'Follow one slow movement cue at a time.';

    if (engine?.enabled) {
      const spoke = engine.repeatLastInstruction();
      if (!spoke) {
        emitCoachReply(prepareText, enPrepare, lang);
      }
    } else {
      emitCoachReply(prepareText, enPrepare, lang);
    }
  }, [coachLanguageMode, definition?.feedbackRules?.start, emitCoachReply, exerciseSlug]);

  const handleToggleScreenExpand = useCallback(() => {
    setIsScreenExpanded((prev) => !prev);
  }, []);

  useEffect(() => {
    if (!isScreenExpanded || typeof window === 'undefined') return undefined;
    layoutRef.current?.scrollTo?.({ top: 0 });
    window.scrollTo?.({ top: 0 });
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setIsScreenExpanded(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isScreenExpanded]);

  const handleConfirmPainFreeResume = useCallback(() => {
    setSafetyPauseReason(null);
    controllerRef.current?.resume();
    voiceEngineRef.current?.resetFrameStreaks();
    setIsPaused(false);
    const lang = voiceEngineRef.current?.resolvedLanguage || (coachLanguageMode === 'te' ? 'te' : 'en');
    const msg = BILINGUAL_GENERAL_CUES[lang]?.resumed || BILINGUAL_GENERAL_CUES.en.resumed;
    emitCoachReply(msg, BILINGUAL_GENERAL_CUES.en.resumed, lang);
  }, [coachLanguageMode, emitCoachReply]);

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
      latestPostureAlertRef.current = data?.analysis?.postureAlert || null;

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
    if (safetyPauseReasonRef.current === 'pain') {
      return;
    }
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
    if (isPaused && !safetyPauseReasonRef.current && controllerRef.current) {
      controllerRef.current.resume();
      setIsPaused(false);
    }
  }, [isPaused]);

  const handleCompleteRoutine = async () => {
    if (isSaving) return;
    const ctrl = controllerRef.current;
    if (!ctrl) return;

    voiceEngineRef.current?.stop();
    listenerRef.current?.stop();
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
    listenerRef.current?.stop();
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
    <div
      ref={layoutRef}
      className={`dashboard-layout session-page-layout ${isScreenExpanded ? 'session-page-expanded' : ''}`}
    >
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
          <div className="session-main-column">
            <div
              className="session-top-toolbar"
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

              {/* Accessible AI Voice Guidance Switch & Two-Way Bilingual Controls (Default OFF) */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {/* Language Mode Selector: English / Telugu / Auto */}
                <div
                  role="group"
                  aria-label="Coach Language"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    borderRadius: 'var(--radius-sm)',
                    background: 'var(--bg-card)',
                    border: '1px solid var(--border-light)',
                    padding: 2,
                  }}
                >
                  {[
                    { id: 'en', label: 'English' },
                    { id: 'te', label: 'తెలుగు (Telugu)' },
                    { id: 'auto', label: 'Auto' },
                  ].map((opt) => {
                    const active = coachLanguageMode === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => handleChangeLanguageMode(opt.id)}
                        aria-pressed={active}
                        style={{
                          padding: '4px 10px',
                          fontSize: '0.75rem',
                          fontWeight: active ? 700 : 500,
                          borderRadius: 4,
                          border: 'none',
                          background: active ? 'var(--primary-600)' : 'transparent',
                          color: active ? '#ffffff' : 'var(--text-main)',
                          cursor: 'pointer',
                        }}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>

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

                {/* Two-Way Microphone Control */}
                <button
                  id="ai-voice-mic-toggle"
                  type="button"
                  onClick={handleToggleMic}
                  disabled={!speechRecSupported}
                  aria-pressed={micEnabled}
                  aria-label={micEnabled ? 'Stop voice commands' : 'Start voice commands'}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    padding: '6px 12px',
                    borderRadius: 'var(--radius-md)',
                    border: `1px solid ${micEnabled ? '#22c55e' : 'var(--border-light)'}`,
                    background: micEnabled ? '#f0fdf4' : 'var(--bg-card)',
                    color: !speechRecSupported ? 'var(--text-muted)' : micEnabled ? '#15803d' : 'var(--text-main)',
                    fontSize: '0.78rem',
                    fontWeight: 600,
                    cursor: speechRecSupported ? 'pointer' : 'not-allowed',
                  }}
                >
                  {micEnabled ? <MicIcon size={15} /> : <MicOffIcon size={15} />}
                  <span>
                    {!speechRecSupported
                      ? 'Mic Unsupported'
                      : recognitionStatus === RECOGNITION_STATUS.PAUSED_FOR_TTS
                      ? 'Listening (Coach Speaking)'
                      : micEnabled
                      ? 'Mic Listening'
                      : 'Speak to Coach'}
                  </span>
                </button>
              </div>
            </div>

            {/* Bilingual Audio Preferences & Quick Coach Bar */}
            <div
              className="session-audio-prefs"
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 10,
                flexWrap: 'wrap',
                padding: '8px 12px',
                marginBottom: 12,
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-surface)',
                border: '1px solid var(--border-subtle)',
                fontSize: '0.78rem',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--text-muted)', fontWeight: 600 }}>
                  <span>Speed ({voiceRate.toFixed(2)}x)</span>
                  <input
                    type="range"
                    min="0.75"
                    max="1.25"
                    step="0.05"
                    value={voiceRate}
                    aria-label="Voice speed"
                    onChange={(e) => {
                      const next = Number(e.target.value);
                      setVoiceRate(next);
                      voiceEngineRef.current?.setRate(next);
                    }}
                    style={{ width: 76 }}
                  />
                </label>

                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--text-muted)', fontWeight: 600 }}>
                  <span>Vol ({Math.round(voiceVolume * 100)}%)</span>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.1"
                    value={voiceVolume}
                    aria-label="Voice volume"
                    onChange={(e) => {
                      const next = Number(e.target.value);
                      setVoiceVolume(next);
                      voiceEngineRef.current?.setVolume(next);
                    }}
                    style={{ width: 68 }}
                  />
                </label>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={handleRepeatInstruction}
                  style={{
                    padding: '4px 10px',
                    borderRadius: 'var(--radius-sm)',
                    border: '1px solid var(--border-light)',
                    background: 'var(--bg-card)',
                    color: 'var(--text-main)',
                    fontSize: '0.76rem',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  Repeat Cue
                </button>
                <button
                  type="button"
                  onClick={() => handleTriggerPainSafetyLock()}
                  style={{
                    padding: '4px 10px',
                    borderRadius: 'var(--radius-sm)',
                    border: '1px solid #fecaca',
                    background: '#fef2f2',
                    color: '#b91c1c',
                    fontSize: '0.76rem',
                    fontWeight: 700,
                    cursor: 'pointer',
                  }}
                >
                  Report Pain / Pause
                </button>
              </div>
            </div>

            {/* Honest Telugu Device Voice Fallback Notice */}
            {(coachLanguageMode === 'te' || lastCaption?.fallback) && !voiceAvailability.teAvailable && (
              <div
                role="status"
                style={{
                  marginBottom: 12,
                  padding: '8px 12px',
                  borderRadius: 'var(--radius-md)',
                  background: '#eff6ff',
                  border: '1px solid #bfdbfe',
                  color: '#1e3a8a',
                  fontSize: '0.78rem',
                }}
              >
                Telugu spoken voice (`te-IN`) is not installed on this browser/PC — Telugu instructions appear visually below with English spoken fallback when Voice Guidance is ON. For spoken Telugu audio on Windows, use Microsoft Edge (Online Natural Telugu voice) or install Windows Settings → Time & language → Speech → Telugu (India).
              </div>
            )}

            {/* Speech Recognition Error / Permission Banner */}
            {recognitionError && (
              <div
                role="alert"
                style={{
                  marginBottom: 12,
                  padding: '8px 12px',
                  borderRadius: 'var(--radius-md)',
                  background: '#fff7ed',
                  border: '1px solid #fed7aa',
                  color: '#9a3412',
                  fontSize: '0.78rem',
                }}
              >
                {recognitionError}
              </div>
            )}

            {/* Pain Safety Lock Banner Requiring Explicit Confirmation Before Resume */}
            {safetyPauseReason === 'pain' && (
              <div
                role="alert"
                style={{
                  marginBottom: 12,
                  padding: '14px 16px',
                  borderRadius: 'var(--radius-md)',
                  background: '#fef2f2',
                  border: '2px solid #ef4444',
                  color: '#7f1d1d',
                }}
              >
                <div style={{ fontWeight: 800, fontSize: '0.95rem', marginBottom: 4 }}>
                  Safety Pause: Pain or Discomfort Reported
                </div>
                <div style={{ fontSize: '0.84rem', marginBottom: 10 }}>
                  {lastCaption?.text || BILINGUAL_GENERAL_CUES.en.painPause}
                </div>
                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  <Button variant="success" size="sm" onClick={handleConfirmPainFreeResume}>
                    Confirm Pain-Free to Resume
                  </Button>
                  <Button variant="outline" size="sm" onClick={handleCompleteRoutine} disabled={isSaving}>
                    Stop & Save Progress
                  </Button>
                </div>
              </div>
            )}

            <PoseCameraView
              onPoseDetected={handlePoseDetected}
              onStatusChange={setCameraStatus}
              isPaused={isPaused}
              exerciseId={exerciseSlug}
              resetKey={resetKey}
              selectedSide={selectedSide}
              className={isScreenExpanded ? 'pose-camera-expanded' : ''}
            />

            {isScreenExpanded && (
              <div
                className="session-expanded-quickbar"
                data-testid="expanded-session-quickbar"
                role="region"
                aria-label="Expanded session controls"
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', fontSize: '0.84rem' }}>
                  <span style={{ fontWeight: 800, color: 'var(--primary-600)' }}>
                    Reps: {currentRepsInSet}/{targetReps} • Set {currentSet}/{targetSets}
                  </span>
                  <span style={{ color: 'var(--text-muted)', fontWeight: 600 }}>
                    {poseData.isTracking ? `AI Tracking: ${poseData.score}%` : `Camera: ${cameraStatus}`}
                  </span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    disabled={!voiceSupported}
                    onClick={handleToggleVoiceGuidance}
                    style={{
                      padding: '6px 10px',
                      borderRadius: 'var(--radius-sm)',
                      border: `1px solid ${voiceEnabled ? 'var(--primary-400)' : 'var(--border-light)'}`,
                      background: voiceEnabled ? 'var(--primary-50, #eff6ff)' : 'var(--bg-card)',
                      color: voiceEnabled ? 'var(--primary-700)' : 'var(--text-main)',
                      fontSize: '0.76rem',
                      fontWeight: 700,
                      cursor: voiceSupported ? 'pointer' : 'not-allowed',
                    }}
                  >
                    Voice: {voiceEnabled ? 'ON' : 'OFF'}
                  </button>
                  <button
                    type="button"
                    disabled={!speechRecSupported}
                    onClick={handleToggleMic}
                    style={{
                      padding: '6px 10px',
                      borderRadius: 'var(--radius-sm)',
                      border: `1px solid ${micEnabled ? '#22c55e' : 'var(--border-light)'}`,
                      background: micEnabled ? '#f0fdf4' : 'var(--bg-card)',
                      color: micEnabled ? '#15803d' : 'var(--text-main)',
                      fontSize: '0.76rem',
                      fontWeight: 700,
                      cursor: speechRecSupported ? 'pointer' : 'not-allowed',
                    }}
                  >
                    {micEnabled ? 'Mic: ON' : 'Mic'}
                  </button>
                  <button
                    type="button"
                    disabled={safetyPauseReason === 'pain'}
                    onClick={handlePauseResume}
                    style={{
                      padding: '6px 12px',
                      borderRadius: 'var(--radius-sm)',
                      border: '1px solid var(--border-light)',
                      background: isPaused ? '#f0fdf4' : 'var(--bg-card)',
                      color: isPaused ? '#15803d' : 'var(--text-main)',
                      fontSize: '0.78rem',
                      fontWeight: 700,
                      cursor: safetyPauseReason === 'pain' ? 'not-allowed' : 'pointer',
                    }}
                  >
                    {safetyPauseReason === 'pain' ? 'Pain Lock' : isPaused ? 'Resume' : 'Pause'}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleTriggerPainSafetyLock()}
                    style={{
                      padding: '6px 12px',
                      borderRadius: 'var(--radius-sm)',
                      border: '1px solid #fecaca',
                      background: '#fef2f2',
                      color: '#b91c1c',
                      fontSize: '0.78rem',
                      fontWeight: 700,
                      cursor: 'pointer',
                    }}
                  >
                    Report Pain / Pause
                  </button>
                </div>
              </div>
            )}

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

            {/* Bilingual Two-Way Voice Coach Transcript & Caption Display */}
            {(lastCaption || lastHeardTranscript) && (
              <div
                className="session-voice-captions"
                aria-live="polite"
                style={{
                  marginTop: 10,
                  padding: '10px 14px',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--bg-surface)',
                  border: '1px solid var(--border-subtle)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 4,
                  fontSize: '0.82rem',
                }}
              >
                {lastCaption && (
                  <div style={{ color: 'var(--text-main)', fontWeight: 600 }}>
                    <span style={{ color: 'var(--primary-600)', marginRight: 6 }}>
                      Coach ({lastCaption.lang === 'te' ? 'తెలుగు' : 'EN'}):
                    </span>
                    <span>{lastCaption.text}</span>
                  </div>
                )}
                {lastHeardTranscript && (
                  <div style={{ color: 'var(--text-muted)' }}>
                    <strong>Heard:</strong> “{lastHeardTranscript}”
                  </div>
                )}
              </div>
            )}

            {/* Session Controls Dock */}
            <div
              className="session-controls-dock"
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
                    disabled={safetyPauseReason === 'pain'}
                    onClick={handlePauseResume}
                  >
                    {safetyPauseReason === 'pain' ? 'Pain Lock Active' : isPaused ? 'Resume' : 'Pause'}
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

          <div className="session-side-column" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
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

      {/* Floating Expand / Restore Screen Action Button */}
      <button
        id="session-expand-toggle"
        type="button"
        className={`session-expand-fab ${isScreenExpanded ? 'is-expanded' : ''}`}
        aria-label={isScreenExpanded ? 'Restore Screen' : 'Expand Screen'}
        aria-pressed={isScreenExpanded}
        onClick={handleToggleScreenExpand}
      >
        {isScreenExpanded ? <MinimizeIcon size={17} /> : <MaximizeIcon size={17} />}
        <span>{isScreenExpanded ? 'Restore' : 'Expand Screen'}</span>
      </button>
    </div>
  );
};

export default ExerciseSessionPage;

/**
 * Live AI Voice Guidance Service (English).
 *
 * Uses the browser Web Speech API (SpeechSynthesis) to provide smart,
 * event-driven verbal guidance for active rehabilitation exercises without
 * microphone access or external APIs.
 *
 * Key guarantees:
 * - Default state is OFF.
 * - Switching OFF immediately cancels active speech and clears pending state.
 * - Never speaks on every camera frame (strict transitions + cooldowns).
 * - Gates exercise cues on camera state, tracking validity, and landmark confidence.
 * - Only speaks cues for active catalog exercises ('shoulder-abduction-scapular',
 *   'shoulder-external-rotation').
 */

import {
  MOVEMENT_STATES,
  getExerciseDefinition,
  isExerciseActive,
} from './exerciseDefinitions.js';

export const VOICE_PRIORITY = {
  SET_COMPLETED: 1,
  REP_COMPLETED: 2,
  POSTURE: 3,
  TRACKING: 4,
  PHASE: 5,
  SYSTEM: 6,
};

const DEFAULT_OPTIONS = {
  globalCooldownMs: 2800,
  phaseCooldownMs: 6500,
  postureCooldownMs: 6000,
  trackingCooldownMs: 8500,
  postureConfirmFrames: 3,
  trackingLossConfirmFrames: 12,
  phaseConfirmFrames: 2,
  minConfidence: 0.5,
  lang: 'en-US',
  rate: 0.96,
  pitch: 1.0,
  volume: 1.0,
};

/**
 * Determine whether browser SpeechSynthesis is supported in the current runtime.
 *
 * @param {object} [runtime] Optional custom runtime (e.g. for unit tests)
 * @returns {boolean}
 */
export function isSpeechSynthesisSupported(runtime = null) {
  const target =
    runtime || (typeof window !== 'undefined' ? window : typeof globalThis !== 'undefined' ? globalThis : null);
  if (!target) return false;
  const synth = target.speechSynthesis;
  const Utterance = target.SpeechSynthesisUtterance;
  return Boolean(
    synth &&
      typeof synth.speak === 'function' &&
      typeof synth.cancel === 'function' &&
      typeof Utterance === 'function'
  );
}

/**
 * Select the most natural English SpeechSynthesisVoice available.
 *
 * @param {Array} voices
 * @returns {object|null}
 */
export function selectEnglishVoice(voices) {
  if (!Array.isArray(voices) || voices.length === 0) return null;

  const englishVoices = voices.filter(
    (v) => v && typeof v.lang === 'string' && v.lang.toLowerCase().startsWith('en')
  );
  if (englishVoices.length === 0) return null;

  const scored = englishVoices
    .map((voice) => {
      const lang = String(voice.lang || '').toLowerCase();
      const name = String(voice.name || '').toLowerCase();
      let score = 0;
      if (lang === 'en-us' || lang === 'en_us') score += 4;
      else if (lang === 'en-gb' || lang === 'en_gb') score += 3;
      if (name.includes('natural') || name.includes('neural') || name.includes('aria') || name.includes('samantha') || name.includes('google us')) {
        score += 5;
      }
      if (voice.localService) score += 2;
      if (voice.default) score += 1;
      return { voice, score };
    })
    .sort((a, b) => b.score - a.score);

  return scored[0].voice;
}

/**
 * Extract structured English voice cues for an active exercise slug.
 * Returns null for unsupported or temporarily inactive exercises.
 *
 * @param {string|null|undefined} exerciseSlug
 * @returns {object|null}
 */
export function getVoiceCuesForExercise(exerciseSlug) {
  if (!exerciseSlug || !isExerciseActive(exerciseSlug)) return null;
  const def = getExerciseDefinition(exerciseSlug);
  if (!def || !def.voiceCues) return null;
  return def.voiceCues;
}

/**
 * VoiceGuidanceEngine
 * Converts exercise telemetry snapshots into non-spammy spoken cues.
 */
export class VoiceGuidanceEngine {
  /**
   * @param {string|null|undefined} exerciseSlug
   * @param {object} [options]
   */
  constructor(exerciseSlug, options = {}) {
    this.options = { ...DEFAULT_OPTIONS, ...options };
    this.runtime =
      options.runtime ||
      (typeof window !== 'undefined' ? window : typeof globalThis !== 'undefined' ? globalThis : null);
    this.exerciseSlug = exerciseSlug || null;
    this.cues = getVoiceCuesForExercise(this.exerciseSlug);
    this.enabled = false;
    this.supported = isSpeechSynthesisSupported(this.runtime);

    // Speech lifecycle state
    this.isSpeakingFlag = false;
    this.activePriority = null;
    this.lastSpokenAt = 0;
    this.lastCueTimestamps = new Map();
    this.lastSpokenMessage = null;
    this.cachedVoice = null;

    // Event deduplication & confirmation state
    this.lastMovementState = null;
    this.stablePhaseCandidate = null;
    this.stablePhaseFrames = 0;
    this.hasReachedTargetInCycle = false;

    this.postureAlertFrames = 0;
    this.postureAlertIndex = 0;
    this.lowConfidenceFrames = 0;
    this.hasCompletedRepSpeechKey = null;
    this.hasAnnouncedSetKeys = new Set();
    this._safetyTimer = null;

    // Optional listeners for UI diagnostics / testing
    this.onSpeechStart = typeof options.onSpeechStart === 'function' ? options.onSpeechStart : null;
    this.onSpeechEnd = typeof options.onSpeechEnd === 'function' ? options.onSpeechEnd : null;

    this._handleVoicesChanged = () => {
      this._refreshVoice();
    };
    this._attachVoiceListener();
    this._refreshVoice();
  }

  _getSynth() {
    if (!this.runtime || !this.supported) return null;
    return this.runtime.speechSynthesis || null;
  }

  _attachVoiceListener() {
    const synth = this._getSynth();
    if (synth && typeof synth.addEventListener === 'function') {
      synth.addEventListener('voiceschanged', this._handleVoicesChanged);
    }
  }

  _refreshVoice() {
    const synth = this._getSynth();
    if (!synth || typeof synth.getVoices !== 'function') return;
    try {
      const voices = synth.getVoices();
      const selected = selectEnglishVoice(voices);
      if (selected) {
        this.cachedVoice = selected;
      }
    } catch {
      // Ignore voice enumeration errors in restricted environments
    }
  }

  /**
   * Toggle voice guidance ON or OFF.
   * Turning OFF immediately cancels current and queued speech.
   *
   * @param {boolean} nextEnabled
   * @param {{ announceOnEnable?: boolean, now?: number }} [opts]
   * @returns {boolean} Current enabled state
   */
  setEnabled(nextEnabled, opts = {}) {
    const targetState = Boolean(nextEnabled);
    if (targetState === this.enabled) return this.enabled;

    this.enabled = targetState;

    if (!this.enabled) {
      this.stop();
      return false;
    }

    // Switched ON cleanly reset transient streaks so stale frames aren't spoken
    this.resetFrameStreaks();
    this._refreshVoice();

    const announceOnEnable = opts.announceOnEnable !== false;
    if (announceOnEnable && this.supported && this.cues?.enabled) {
      this.speakCue(this.cues.enabled, VOICE_PRIORITY.SYSTEM, {
        now: opts.now ?? Date.now(),
        key: 'system:enabled',
        cooldownMs: 0,
        interrupt: true,
      });
    }

    return true;
  }

  /**
   * Immediately stop active speech and cancel any browser speech queue.
   */
  stop() {
    if (this._safetyTimer) {
      clearTimeout(this._safetyTimer);
      this._safetyTimer = null;
    }
    this.isSpeakingFlag = false;
    this.activePriority = null;
    const synth = this._getSynth();
    if (synth && typeof synth.cancel === 'function') {
      try {
        synth.cancel();
      } catch {
        // Ignore browser cancel error
      }
    }
    this.onSpeechEnd?.();
  }

  /**
   * Reset frame-level hysteresis counters (used on pause, resume, or set reset).
   */
  resetFrameStreaks() {
    this.lastMovementState = null;
    this.stablePhaseCandidate = null;
    this.stablePhaseFrames = 0;
    this.hasReachedTargetInCycle = false;
    this.postureAlertFrames = 0;
    this.lowConfidenceFrames = 0;
  }

  /**
   * Reset all state for a new set while keeping cooldowns sensible.
   */
  resetForNewSet() {
    this.resetFrameStreaks();
    this.hasCompletedRepSpeechKey = null;
  }

  /**
   * Cleanup listeners and cancel speech when component unmounts.
   */
  dispose() {
    this.enabled = false;
    this.stop();
    const synth = this._getSynth();
    if (synth && typeof synth.removeEventListener === 'function') {
      synth.removeEventListener('voiceschanged', this._handleVoicesChanged);
    }
  }

  /**
   * Attempt to speak a single phrase respecting cooldowns and active priority.
   *
   * @param {string} text
   * @param {number} priority
   * @param {{ key?: string, cooldownMs?: number, interrupt?: boolean, now?: number }} [meta]
   * @returns {boolean} True if speech was initiated
   */
  speakCue(text, priority, meta = {}) {
    if (!this.enabled || !this.supported || !this.cues) return false;
    const cleanText = typeof text === 'string' ? text.trim() : '';
    if (!cleanText) return false;

    const now = typeof meta.now === 'number' ? meta.now : Date.now();
    const key = meta.key || cleanText;
    const cooldownMs =
      typeof meta.cooldownMs === 'number' ? meta.cooldownMs : this.options.globalCooldownMs;
    const interrupt = Boolean(meta.interrupt);

    // Per-cue cooldown check
    if (cooldownMs > 0 && this.lastCueTimestamps.has(key)) {
      if (now - this.lastCueTimestamps.get(key) < cooldownMs) {
        return false;
      }
    }

    // Global speech spacing check (allow urgent interrupts only for Set Completed / explicit interrupt)
    if (!interrupt && this.lastSpokenAt > 0) {
      if (now - this.lastSpokenAt < this.options.globalCooldownMs) {
        return false;
      }
    }

    const synth = this._getSynth();
    const Utterance = this.runtime?.SpeechSynthesisUtterance;
    if (!synth || typeof Utterance !== 'function') return false;

    const currentlySpeaking = Boolean(this.isSpeakingFlag || synth.speaking || synth.pending);
    if (currentlySpeaking) {
      const canPreempt =
        interrupt || (this.activePriority !== null && priority < this.activePriority);
      if (!canPreempt) {
        return false;
      }
      try {
        synth.cancel();
      } catch {
        // Ignore cancel failure
      }
    }

    const utterance = new Utterance(cleanText);
    utterance.lang = this.options.lang;
    utterance.rate = this.options.rate;
    utterance.pitch = this.options.pitch;
    utterance.volume = this.options.volume;
    if (this.cachedVoice) {
      utterance.voice = this.cachedVoice;
    }

    let startedEmitted = false;
    const emitStart = () => {
      if (!startedEmitted) {
        startedEmitted = true;
        this.isSpeakingFlag = true;
        this.activePriority = priority;
        this.onSpeechStart?.(cleanText, priority);
      }
    };

    const handleFinish = () => {
      if (this._safetyTimer) {
        clearTimeout(this._safetyTimer);
        this._safetyTimer = null;
      }
      this.isSpeakingFlag = false;
      this.activePriority = null;
      this.onSpeechEnd?.();
    };

    utterance.onstart = emitStart;
    utterance.onend = handleFinish;
    utterance.onerror = handleFinish;

    this.lastSpokenAt = now;
    this.lastCueTimestamps.set(key, now);
    this.lastSpokenMessage = cleanText;
    this.isSpeakingFlag = true;
    this.activePriority = priority;

    if (this._safetyTimer) {
      clearTimeout(this._safetyTimer);
    }
    this._safetyTimer = setTimeout(handleFinish, 8000);
    this._safetyTimer.unref?.();

    try {
      synth.speak(utterance);
      emitStart();
      return true;
    } catch {
      handleFinish();
      return false;
    }
  }

  /**
   * Announce set completion once per finished set.
   *
   * @param {number} completedSetNumber
   * @param {{ now?: number }} [meta]
   * @returns {boolean}
   */
  announceSetCompleted(completedSetNumber, meta = {}) {
    if (!this.enabled || !this.cues?.setCompleted) return false;
    const setKey = `set:${completedSetNumber}`;
    if (this.hasAnnouncedSetKeys.has(setKey)) return false;
    this.hasAnnouncedSetKeys.add(setKey);
    return this.speakCue(this.cues.setCompleted, VOICE_PRIORITY.SET_COMPLETED, {
      key: `setCompleted:${completedSetNumber}`,
      cooldownMs: 0,
      interrupt: true,
      now: meta.now,
    });
  }

  /**
   * Evaluate live exercise frame data and trigger smart voice cues only on meaningful events.
   *
   * @param {object} frame
   * @param {boolean} [frame.isPaused]
   * @param {string} [frame.cameraStatus]
   * @param {boolean} [frame.isTracking]
   * @param {object|null} [frame.analysis]
   * @param {object|null} [frame.repData]
   * @param {number} [frame.currentSet=1]
   * @param {number} [frame.now]
   * @returns {string|null} Phrase spoken, or null if silent
   */
  processFrame(frame = {}) {
    if (!this.enabled || !this.supported || !this.cues) return null;

    const {
      isPaused = false,
      cameraStatus = 'active',
      isTracking = false,
      analysis = null,
      repData = null,
      currentSet = 1,
      targetReps = null,
      now = Date.now(),
    } = frame;

    if (isPaused || cameraStatus !== 'active') {
      return null;
    }

    // 1. Tracking & confidence gate: suppress movement/posture speech when pose is invalid/untrusted
    const confidence = typeof analysis?.confidence === 'number' ? analysis.confidence : 0;
    const hasLowConfidence =
      !isTracking ||
      !analysis ||
      !analysis.valid ||
      analysis.cameraUnstable === true ||
      analysis.state === MOVEMENT_STATES.LOW_CONFIDENCE ||
      analysis.state === MOVEMENT_STATES.INVALID ||
      confidence < this.options.minConfidence;

    if (hasLowConfidence) {
      this.postureAlertFrames = 0;
      this.stablePhaseFrames = 0;
      this.lowConfidenceFrames += 1;

      if (
        this.lowConfidenceFrames >= this.options.trackingLossConfirmFrames &&
        this.cues.lowConfidence
      ) {
        const spoke = this.speakCue(this.cues.lowConfidence, VOICE_PRIORITY.TRACKING, {
          key: 'tracking:lowConfidence',
          cooldownMs: this.options.trackingCooldownMs,
          now,
        });
        if (spoke) return this.cues.lowConfidence;
      }
      return null;
    }

    this.lowConfidenceFrames = 0;

    // 2. Set or repetition completion event (deduplicated per set / rep count)
    if (repData?.rep_completed && typeof repData.rep_count === 'number' && repData.rep_count > 0) {
      if (typeof targetReps === 'number' && targetReps > 0 && repData.rep_count >= targetReps) {
        const setKey = `set:${currentSet}`;
        if (!this.hasAnnouncedSetKeys.has(setKey)) {
          this.hasCompletedRepSpeechKey = `${currentSet}:${repData.rep_count}`;
          this.hasReachedTargetInCycle = false;
          const spokeSet = this.announceSetCompleted(currentSet, { now });
          if (spokeSet) return this.cues.setCompleted;
        }
      }

      const repKey = `${currentSet}:${repData.rep_count}`;
      if (this.hasCompletedRepSpeechKey !== repKey && this.cues.repCompleted) {
        this.hasCompletedRepSpeechKey = repKey;
        this.hasReachedTargetInCycle = false;
        const spoke = this.speakCue(this.cues.repCompleted, VOICE_PRIORITY.REP_COMPLETED, {
          key: `rep:${repKey}`,
          cooldownMs: 0,
          interrupt: true,
          now,
        });
        if (spoke) return this.cues.repCompleted;
      }
    }

    // 3. Sustained posture alert (requires multiple consecutive valid frames before speaking)
    if (analysis.postureAlert) {
      this.postureAlertFrames += 1;
      if (this.postureAlertFrames >= this.options.postureConfirmFrames) {
        const postureList = Array.isArray(this.cues.posture) ? this.cues.posture : [];
        if (postureList.length > 0) {
          const phrase = postureList[this.postureAlertIndex % postureList.length];
          const spoke = this.speakCue(phrase, VOICE_PRIORITY.POSTURE, {
            key: `posture:${this.exerciseSlug}`,
            cooldownMs: this.options.postureCooldownMs,
            now,
          });
          if (spoke) {
            this.postureAlertIndex += 1;
            this.postureAlertFrames = 0;
            return phrase;
          }
        }
      }
    } else {
      this.postureAlertFrames = 0;
    }

    // 4. Meaningful movement phase transitions
    const state = analysis.state;
    if (state === MOVEMENT_STATES.TARGET) {
      this.hasReachedTargetInCycle = true;
    } else if (state === MOVEMENT_STATES.START) {
      this.hasReachedTargetInCycle = false;
    }

    if (state !== this.lastMovementState) {
      if (this.stablePhaseCandidate === state) {
        this.stablePhaseFrames += 1;
      } else {
        this.stablePhaseCandidate = state;
        this.stablePhaseFrames = 1;
      }

      if (this.stablePhaseFrames >= this.options.phaseConfirmFrames) {
        const prevState = this.lastMovementState;
        this.lastMovementState = state;
        this.stablePhaseCandidate = null;
        this.stablePhaseFrames = 0;

        if (state === MOVEMENT_STATES.MOVING && prevState === MOVEMENT_STATES.START && this.cues.moving) {
          const spoke = this.speakCue(this.cues.moving, VOICE_PRIORITY.PHASE, {
            key: `phase:moving:${this.exerciseSlug}`,
            cooldownMs: this.options.phaseCooldownMs,
            now,
          });
          if (spoke) return this.cues.moving;
        }

        if (
          state === MOVEMENT_STATES.RETURNING &&
          (this.hasReachedTargetInCycle || prevState === MOVEMENT_STATES.TARGET) &&
          this.cues.returning
        ) {
          const spoke = this.speakCue(this.cues.returning, VOICE_PRIORITY.PHASE, {
            key: `phase:returning:${this.exerciseSlug}`,
            cooldownMs: this.options.phaseCooldownMs,
            now,
          });
          if (spoke) return this.cues.returning;
        }
      }
    } else {
      this.stablePhaseCandidate = null;
      this.stablePhaseFrames = 0;
    }

    return null;
  }
}

export function createVoiceGuidanceEngine(exerciseSlug, options = {}) {
  return new VoiceGuidanceEngine(exerciseSlug, options);
}

/**
 * Bilingual AI Voice Guidance Engine (English & Telugu)
 *
 * Uses the browser's built-in Web Speech API (window.speechSynthesis) so it stays
 * completely free, offline-capable where supported, and decoupled from MediaPipe/camera.
 *
 * Safety & Design guarantees:
 * - Default state is OFF.
 * - Never speaks Telugu text using an English or mismatched voice (falls back to
 *   visual Telugu captions + optional concise English audio when Telugu voice is absent).
 * - Strict priority ordering, per-cue cooldowns, hysteresis frame confirmation,
 *   tracking-loss gating, speed warning detection, and non-overlapping utterance control.
 */

import { getExerciseDefinition, isExerciseActive, MOVEMENT_STATES } from './exerciseDefinitions.js';
import {
  BILINGUAL_EXERCISE_CUES,
  BILINGUAL_GENERAL_CUES,
  SUPPORTED_COACH_LANGUAGES,
  resolvePostureCueText,
} from './bilingualCoachContent.js';

export const VOICE_LANG_MODES = SUPPORTED_COACH_LANGUAGES;

export const VOICE_PRIORITY = {
  SAFETY: 0,
  USER_COMMAND: 1,
  SET_COMPLETED: 2,
  REP_COMPLETED: 3,
  POSTURE: 4,
  TRACKING: 5,
  PHASE: 6,
  INSTRUCTION: 6,
  SYSTEM: 7,
  MOTIVATION: 8,
};

const DEFAULT_OPTIONS = {
  globalCooldownMs: 2800,
  phaseCooldownMs: 6500,
  postureCooldownMs: 6000,
  trackingCooldownMs: 8500,
  postureConfirmFrames: 3,
  trackingLossConfirmFrames: 12,
  phaseConfirmFrames: 2,
  holdConfirmFrames: 6,
  speedConfirmFrames: 3,
  maxAngularSpeedDegPerSec: 125,
  minConfidence: 0.5,
  languageMode: 'en',
  lang: 'en-US',
  rate: 0.96,
  pitch: 1.0,
  volume: 1.0,
  maxQueueSize: 2,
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
      if (lang === 'en-in' || lang === 'en_in') score += 4;
      else if (lang === 'en-us' || lang === 'en_us') score += 4;
      else if (lang === 'en-gb' || lang === 'en_gb') score += 3;
      if (
        name.includes('natural') ||
        name.includes('neural') ||
        name.includes('aria') ||
        name.includes('samantha') ||
        name.includes('google us')
      ) {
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
 * Select a genuine Telugu SpeechSynthesisVoice if present on the user's device.
 * Returns null if no Telugu voice is installed (never substitutes an English voice).
 *
 * @param {Array} voices
 * @returns {object|null}
 */
export function selectTeluguVoice(voices) {
  if (!Array.isArray(voices) || voices.length === 0) return null;

  const teluguVoices = voices.filter((v) => {
    if (!v) return false;
    const lang = String(v.lang || '').toLowerCase();
    const name = String(v.name || '').toLowerCase();
    return lang.startsWith('te') || name.includes('telugu');
  });
  if (teluguVoices.length === 0) return null;

  const scored = teluguVoices
    .map((voice) => {
      const lang = String(voice.lang || '').toLowerCase();
      const name = String(voice.name || '').toLowerCase();
      let score = 0;
      if (lang === 'te-in' || lang === 'te_in') score += 4;
      if (name.includes('natural') || name.includes('neural') || name.includes('google')) score += 4;
      if (voice.localService) score += 2;
      if (voice.default) score += 1;
      return { voice, score };
    })
    .sort((a, b) => b.score - a.score);

  return scored[0].voice;
}

/**
 * Select a matching voice strictly for the requested language ('en' or 'te').
 * Never returns an English voice when Telugu is requested.
 */
export function selectVoiceForLanguage(voices, targetLang = 'en') {
  const normalizedLang = targetLang === 'te' ? 'te' : 'en';
  if (normalizedLang === 'te') {
    const voice = selectTeluguVoice(voices);
    const rawLang = String(voice?.lang || '').trim();
    const canonicalLang =
      rawLang && rawLang.toLowerCase().startsWith('te')
        ? rawLang.replace('_', '-')
        : 'te-IN';
    return {
      voice,
      available: Boolean(voice),
      langTag: canonicalLang === 'te' ? 'te-IN' : canonicalLang,
      requestedLang: 'te',
    };
  }

  const voice = selectEnglishVoice(voices);
  return {
    voice,
    available: Boolean(voice),
    langTag: voice?.lang || 'en-US',
    requestedLang: 'en',
  };
}

/**
 * Inspect device voice availability across English and Telugu.
 */
export function getVoiceAvailability(runtime = null) {
  const target =
    runtime || (typeof window !== 'undefined' ? window : typeof globalThis !== 'undefined' ? globalThis : null);
  const supported = isSpeechSynthesisSupported(target);
  if (!supported || !target?.speechSynthesis || typeof target.speechSynthesis.getVoices !== 'function') {
    return {
      supported,
      voicesCount: 0,
      enAvailable: false,
      teAvailable: false,
      englishVoice: null,
      teluguVoice: null,
    };
  }

  let voices = [];
  try {
    voices = target.speechSynthesis.getVoices() || [];
  } catch {
    voices = [];
  }

  const englishVoice = selectEnglishVoice(voices);
  const teluguVoice = selectTeluguVoice(voices);

  return {
    supported: true,
    voicesCount: voices.length,
    enAvailable: Boolean(englishVoice),
    teAvailable: Boolean(teluguVoice),
    englishVoice,
    teluguVoice,
  };
}

/**
 * Extract structured voice cues for an active exercise slug in English or Telugu.
 * Honors explicit backend catalog/prescription activation status when provided.
 *
 * @param {string|null|undefined} exerciseSlug
 * @param {'en'|'te'} [lang='en']
 * @param {{ catalogDoc?: object|null, exerciseIsActive?: boolean|null }} [options={}]
 * @returns {object|null}
 */
export function getVoiceCuesForExercise(exerciseSlug, lang = 'en', options = {}) {
  const resolvedCatalog =
    typeof options?.exerciseIsActive === 'boolean'
      ? { is_active: options.exerciseIsActive }
      : options?.catalogDoc || null;
  if (!exerciseSlug || !isExerciseActive(exerciseSlug, resolvedCatalog)) return null;

  const resolvedLang = lang === 'te' ? 'te' : 'en';
  const bilingual = BILINGUAL_EXERCISE_CUES[exerciseSlug];
  if (bilingual && bilingual[resolvedLang]) {
    return bilingual[resolvedLang];
  }
  const def = getExerciseDefinition(exerciseSlug);
  if (!def) return null;
  if (def.voiceCues) return def.voiceCues;
  if (def.feedbackRules) {
    return {
      enabled: BILINGUAL_GENERAL_CUES.en.voiceEnabled,
      prepare: def.feedbackRules.start || BILINGUAL_GENERAL_CUES.en.defaultStartTip,
      moving: def.feedbackRules.moving || null,
      target: def.feedbackRules.target || null,
      returning: def.feedbackRules.returning || null,
      posture: def.postureRules?.asymmetryWarning
        ? [def.postureRules.asymmetryWarning]
        : def.postureRules?.shoulderTiltWarning
        ? [def.postureRules.shoulderTiltWarning]
        : [],
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      lowConfidence: def.feedbackRules.lowConfidence || BILINGUAL_GENERAL_CUES.en.lowConfidence,
    };
  }
  return null;
}

/**
 * VoiceGuidanceEngine
 * Converts exercise telemetry snapshots & conversational replies into non-spammy spoken cues.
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
    this.catalogDoc =
      typeof options.exerciseIsActive === 'boolean'
        ? { is_active: options.exerciseIsActive }
        : options.catalogDoc || null;

    const initialMode =
      options.languageMode === 'te' || options.languageMode === 'auto' ? options.languageMode : 'en';
    this.languageMode = initialMode;
    this.resolvedLanguage = initialMode === 'te' ? 'te' : 'en';

    this.cues = getVoiceCuesForExercise(this.exerciseSlug, this.resolvedLanguage, {
      catalogDoc: this.catalogDoc,
    });
    this.englishCues = getVoiceCuesForExercise(this.exerciseSlug, 'en', {
      catalogDoc: this.catalogDoc,
    });
    this.enabled = false;
    this.supported = isSpeechSynthesisSupported(this.runtime);

    // Speech lifecycle state
    this.isSpeakingFlag = false;
    this.activePriority = null;
    this.lastSpokenAt = 0;
    this.lastCueTimestamps = new Map();
    this.lastSpokenMessage = null;
    this.lastInstructionCue = null;
    this.cachedVoice = null;
    this.englishVoice = null;
    this.teluguVoice = null;
    this.speechQueue = [];

    // Event deduplication & confirmation state
    this.lastMovementState = null;
    this.stablePhaseCandidate = null;
    this.stablePhaseFrames = 0;
    this.targetHoldFrames = 0;
    this.hasAnnouncedHoldInCycle = false;
    this.hasReachedTargetInCycle = false;

    this.postureAlertFrames = 0;
    this.postureAlertIndex = 0;
    this.lowConfidenceFrames = 0;
    this.fastSpeedFrames = 0;
    this.prevValidAngle = null;
    this.prevValidAngleAt = null;
    this.hasCompletedRepSpeechKey = null;
    this.hasAnnouncedSetKeys = new Set();
    this.hasWarnedTeluguUnavailable = false;
    this._safetyTimer = null;
    this._voiceRetryTimers = [];
    this._lastAvailSignature = '';

    // Optional listeners for UI diagnostics / testing
    this.onSpeechStart = typeof options.onSpeechStart === 'function' ? options.onSpeechStart : null;
    this.onSpeechEnd = typeof options.onSpeechEnd === 'function' ? options.onSpeechEnd : null;
    this.onCaption = typeof options.onCaption === 'function' ? options.onCaption : null;
    this.onAvailabilityChange =
      typeof options.onAvailabilityChange === 'function' ? options.onAvailabilityChange : null;

    this._handleVoicesChanged = () => {
      this._refreshVoice(true);
    };
    this._attachVoiceListener();
    this._refreshVoice(true);
    this._scheduleAsyncVoiceCheck();
  }

  _getSynth() {
    if (!this.runtime || !this.supported) return null;
    return this.runtime.speechSynthesis || null;
  }

  _attachVoiceListener() {
    const synth = this._getSynth();
    if (!synth) return;
    if (typeof synth.addEventListener === 'function') {
      synth.addEventListener('voiceschanged', this._handleVoicesChanged);
    } else if ('onvoiceschanged' in synth) {
      this._prevOnVoicesChanged = synth.onvoiceschanged;
      synth.onvoiceschanged = () => {
        this._prevOnVoicesChanged?.();
        this._handleVoicesChanged();
      };
    }
  }

  _scheduleAsyncVoiceCheck() {
    const synth = this._getSynth();
    if (!synth || typeof synth.getVoices !== 'function' || typeof setTimeout !== 'function') return;
    const initial = synth.getVoices() || [];
    if (initial.length > 0 && this.teluguVoice && this.englishVoice) return;
    for (const delay of [300, 1200]) {
      const tid = setTimeout(() => {
        this._refreshVoice(false);
      }, delay);
      tid.unref?.();
      this._voiceRetryTimers.push(tid);
    }
  }

  getAvailability() {
    return getVoiceAvailability(this.runtime);
  }

  _refreshVoice(forceNotify = false) {
    const synth = this._getSynth();
    if (!synth || typeof synth.getVoices !== 'function') return;
    try {
      const voices = synth.getVoices() || [];
      this.englishVoice = selectEnglishVoice(voices);
      this.teluguVoice = selectTeluguVoice(voices);

      if (this.teluguVoice) {
        this.hasWarnedTeluguUnavailable = false;
      }

      if (this.resolvedLanguage === 'te') {
        this.cachedVoice = this.teluguVoice || null;
      } else {
        this.cachedVoice = this.englishVoice || null;
      }

      const avail = this.getAvailability();
      const sig = `${avail.voicesCount}:${avail.enAvailable}:${avail.teAvailable}`;
      if (forceNotify || sig !== this._lastAvailSignature) {
        this._lastAvailSignature = sig;
        this.onAvailabilityChange?.(avail);
      }
    } catch {
      // Ignore voice enumeration errors in restricted environments
    }
  }

  /**
   * Update spoken speed multiplier safely within [0.7, 1.4].
   */
  setRate(nextRate) {
    const parsed = Number(nextRate);
    if (!Number.isFinite(parsed)) return this.options.rate;
    this.options.rate = Math.min(1.4, Math.max(0.7, parsed));
    return this.options.rate;
  }

  /**
   * Update spoken volume within [0, 1].
   */
  setVolume(nextVolume) {
    const parsed = Number(nextVolume);
    if (!Number.isFinite(parsed)) return this.options.volume;
    this.options.volume = Math.min(1, Math.max(0, parsed));
    return this.options.volume;
  }

  /**
   * Set coaching language mode: 'en' | 'te' | 'auto'.
   */
  setLanguageMode(nextMode) {
    const validMode =
      nextMode === 'te' || nextMode === 'auto' || nextMode === 'en' ? nextMode : 'en';
    this.languageMode = validMode;
    if (validMode === 'te') {
      this.resolvedLanguage = 'te';
    } else if (validMode === 'en') {
      this.resolvedLanguage = 'en';
    }
    this.cues = getVoiceCuesForExercise(this.exerciseSlug, this.resolvedLanguage, {
      catalogDoc: this.catalogDoc,
    });
    this._refreshVoice();
    return this.resolvedLanguage;
  }

  /**
   * Called in 'auto' mode when speech recognition detects a spoken language.
   */
  setDetectedLanguage(lang) {
    const target = lang === 'te' ? 'te' : 'en';
    if (this.languageMode === 'auto') {
      this.resolvedLanguage = target;
      this.cues = getVoiceCuesForExercise(this.exerciseSlug, this.resolvedLanguage, {
        catalogDoc: this.catalogDoc,
      });
      this._refreshVoice();
    }
    return this.resolvedLanguage;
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

    this.resetFrameStreaks();
    this._refreshVoice();

    const announceOnEnable = opts.announceOnEnable !== false;
    if (announceOnEnable && this.supported && this.cues?.enabled) {
      const enFallback = this.englishCues?.enabled || BILINGUAL_GENERAL_CUES.en.voiceEnabled;
      this.speakCue(this.cues.enabled, VOICE_PRIORITY.SYSTEM, {
        now: opts.now ?? Date.now(),
        key: 'system:enabled',
        cooldownMs: 0,
        interrupt: true,
        lang: this.resolvedLanguage,
        englishFallback: enFallback,
      });
    }

    return true;
  }

  /**
   * Immediately stop active speech and cancel any browser + internal speech queue.
   */
  stop() {
    if (this._safetyTimer) {
      clearTimeout(this._safetyTimer);
      this._safetyTimer = null;
    }
    this.speechQueue = [];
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
    this.targetHoldFrames = 0;
    this.hasAnnouncedHoldInCycle = false;
    this.hasReachedTargetInCycle = false;
    this.postureAlertFrames = 0;
    this.lowConfidenceFrames = 0;
    this.fastSpeedFrames = 0;
    this.prevValidAngle = null;
    this.prevValidAngleAt = null;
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
    for (const tid of this._voiceRetryTimers) {
      clearTimeout(tid);
    }
    this._voiceRetryTimers = [];
    const synth = this._getSynth();
    if (synth && typeof synth.removeEventListener === 'function') {
      synth.removeEventListener('voiceschanged', this._handleVoicesChanged);
    } else if (synth && 'onvoiceschanged' in synth && this._prevOnVoicesChanged !== undefined) {
      synth.onvoiceschanged = this._prevOnVoicesChanged;
    }
  }

  _resolveUtterancePayload(cleanText, meta = {}) {
    const requestedLang = meta.lang === 'te' || meta.lang === 'en' ? meta.lang : this.resolvedLanguage;

    if (requestedLang !== 'te') {
      return {
        displayText: cleanText,
        spokenText: cleanText,
        utteranceLang: this.englishVoice?.lang || this.options.lang || 'en-US',
        voice: this.englishVoice,
        fallbackUsed: false,
        lang: 'en',
      };
    }

    // Strict protection: Never feed Telugu text to a non-Telugu voice.
    if (this.teluguVoice) {
      const rawLang = String(this.teluguVoice.lang || '').trim();
      const canonicalTeLang =
        rawLang && rawLang.toLowerCase().startsWith('te')
          ? rawLang.replace('_', '-')
          : 'te-IN';
      return {
        displayText: cleanText,
        spokenText: cleanText,
        utteranceLang: canonicalTeLang === 'te' ? 'te-IN' : canonicalTeLang,
        voice: this.teluguVoice,
        fallbackUsed: false,
        lang: 'te',
      };
    }

    // Telugu voice missing on this device: emit Telugu caption visually,
    // and only speak an English fallback phrase if provided cleanly.
    let englishFallback = typeof meta.englishFallback === 'string' ? meta.englishFallback.trim() : '';
    if (!englishFallback && !this.hasWarnedTeluguUnavailable) {
      this.hasWarnedTeluguUnavailable = true;
      englishFallback = BILINGUAL_GENERAL_CUES.en.teluguVoiceUnavailableAudio;
    }

    return {
      displayText: cleanText,
      spokenText: englishFallback || null,
      utteranceLang: this.englishVoice?.lang || this.options.lang || 'en-US',
      voice: this.englishVoice,
      fallbackUsed: true,
      lang: 'te',
    };
  }

  _enqueue(item) {
    if (!item || typeof item.text !== 'string') return;
    this.speechQueue = this.speechQueue.filter((q) => q.meta?.key !== item.meta?.key);
    this.speechQueue.push(item);
    this.speechQueue.sort((a, b) => a.priority - b.priority);
    if (this.speechQueue.length > this.options.maxQueueSize) {
      this.speechQueue.length = this.options.maxQueueSize;
    }
  }

  _flushQueue() {
    if (!this.enabled || this.isSpeakingFlag || this.speechQueue.length === 0) return;
    const nextItem = this.speechQueue.shift();
    if (!nextItem) return;
    this.speakCue(nextItem.text, nextItem.priority, {
      ...nextItem.meta,
      fromQueue: true,
      now: Date.now(),
    });
  }

  /**
   * Attempt to speak a single phrase respecting cooldowns, language safety, and active priority.
   *
   * @param {string} text
   * @param {number} priority
   * @param {{ key?: string, cooldownMs?: number, interrupt?: boolean, now?: number, lang?: 'en'|'te', englishFallback?: string, queueIfBusy?: boolean, rememberAsInstruction?: boolean }} [meta]
   * @returns {boolean} True if speech was initiated (or visual Telugu caption + fallback handled)
   */
  speakCue(text, priority, meta = {}) {
    const cleanText = typeof text === 'string' ? text.trim() : '';
    if (!cleanText) return false;

    // Pick up voices that finished loading asynchronously after mount before building payload
    if (!this.teluguVoice || !this.englishVoice) {
      this._refreshVoice(false);
    }

    const payload = this._resolveUtterancePayload(cleanText, meta);

    // Always surface caption to UI callback if enabled (or even for safety notices)
    if (this.enabled) {
      this.onCaption?.({
        text: payload.displayText,
        spokenText: payload.spokenText,
        lang: payload.lang,
        fallback: payload.fallbackUsed,
        fallbackReason: payload.fallbackUsed ? 'telugu_voice_unavailable' : null,
        priority,
      });
    }

    if (meta.rememberAsInstruction !== false && priority <= VOICE_PRIORITY.INSTRUCTION) {
      this.lastInstructionCue = {
        text: payload.displayText,
        englishFallback: meta.englishFallback || null,
        lang: payload.lang,
      };
    }

    if (!this.enabled || !this.supported || (!this.cues && !meta.allowWithoutExercise)) {
      return false;
    }

    // If Telugu voice is absent and there is no English fallback to speak, do not call synth.speak
    if (!payload.spokenText) {
      return false;
    }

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

    // Global speech spacing check (allow interrupts / queue flush / urgent priorities)
    if (!interrupt && !meta.fromQueue && this.lastSpokenAt > 0) {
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
        if (meta.queueIfBusy && priority <= VOICE_PRIORITY.POSTURE) {
          this._enqueue({ text: cleanText, priority, meta });
        }
        return false;
      }
      try {
        synth.cancel();
      } catch {
        // Ignore cancel failure
      }
    }

    const utterance = new Utterance(payload.spokenText);
    utterance.lang = payload.utteranceLang;
    utterance.rate = this.options.rate;
    utterance.pitch = this.options.pitch;
    utterance.volume = this.options.volume;
    if (payload.voice) {
      utterance.voice = payload.voice;
    }

    let startedEmitted = false;
    const emitStart = () => {
      if (!startedEmitted) {
        startedEmitted = true;
        this.isSpeakingFlag = true;
        this.activePriority = priority;
        this.onSpeechStart?.(payload.displayText, priority, payload);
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
      this._flushQueue();
    };

    utterance.onstart = emitStart;
    utterance.onend = handleFinish;
    utterance.onerror = handleFinish;

    this.lastSpokenAt = now;
    this.lastCueTimestamps.set(key, now);
    this.lastSpokenMessage = payload.displayText;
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
   * Speak an urgent pain/safety alert (interrupts current speech immediately).
   */
  speakSafetyAlert(text, meta = {}) {
    const lang = meta.lang || this.resolvedLanguage;
    const fallback = meta.englishFallback || BILINGUAL_GENERAL_CUES.en.painPause;
    return this.speakCue(text, VOICE_PRIORITY.SAFETY, {
      key: meta.key || 'safety:alert',
      cooldownMs: 0,
      interrupt: true,
      allowWithoutExercise: true,
      lang,
      englishFallback: fallback,
      ...meta,
    });
  }

  /**
   * Speak a conversational / command acknowledgment response immediately.
   */
  speakCommandResponse(text, meta = {}) {
    const lang = meta.lang || this.resolvedLanguage;
    return this.speakCue(text, VOICE_PRIORITY.USER_COMMAND, {
      key: meta.key || `cmd:${text.slice(0, 32)}`,
      cooldownMs: 0,
      interrupt: true,
      allowWithoutExercise: true,
      lang,
      ...meta,
    });
  }

  /**
   * Repeat the most recent spoken exercise instruction or initial preparation cue.
   */
  repeatLastInstruction(now = Date.now()) {
    const lang = this.resolvedLanguage;
    if (this.lastInstructionCue?.text) {
      const text =
        this.lastInstructionCue.lang === lang
          ? this.lastInstructionCue.text
          : this.cues?.prepare || this.cues?.moving || this.lastInstructionCue.text;
      const enFallback =
        this.lastInstructionCue.englishFallback ||
        this.englishCues?.prepare ||
        this.englishCues?.moving ||
        BILINGUAL_GENERAL_CUES.en.voiceEnabled;
      return this.speakCue(text, VOICE_PRIORITY.USER_COMMAND, {
        key: `repeat:${now}`,
        cooldownMs: 0,
        interrupt: true,
        lang,
        englishFallback: enFallback,
        now,
      });
    }

    const fallbackCue = this.cues?.prepare || this.cues?.moving;
    if (!fallbackCue) return false;
    return this.speakCue(fallbackCue, VOICE_PRIORITY.USER_COMMAND, {
      key: `repeat:${now}`,
      cooldownMs: 0,
      interrupt: true,
      lang,
      englishFallback: this.englishCues?.prepare || this.englishCues?.moving,
      now,
    });
  }

  /**
   * Explicitly announce completion of a set (used on set advancement).
   */
  announceSetCompleted(completedSetNumber, meta = {}) {
    if (!this.cues?.setCompleted) return false;
    const setKey = `set:${completedSetNumber}`;
    if (this.hasAnnouncedSetKeys.has(setKey)) return false;

    const spoke = this.speakCue(this.cues.setCompleted, VOICE_PRIORITY.SET_COMPLETED, {
      key: setKey,
      cooldownMs: 0,
      interrupt: true,
      lang: this.resolvedLanguage,
      englishFallback: this.englishCues?.setCompleted || 'Set completed. Take a short rest.',
      now: meta.now ?? Date.now(),
    });
    if (spoke) {
      this.hasAnnouncedSetKeys.add(setKey);
    }
    return spoke;
  }

  /**
   * Announce full routine completion.
   */
  announceRoutineCompleted(meta = {}) {
    if (!this.cues?.routineCompleted) return false;
    return this.speakCue(this.cues.routineCompleted, VOICE_PRIORITY.SET_COMPLETED, {
      key: 'routine:completed',
      cooldownMs: 0,
      interrupt: true,
      lang: this.resolvedLanguage,
      englishFallback: this.englishCues?.routineCompleted || 'Exercise completed. Great session today.',
      now: meta.now ?? Date.now(),
    });
  }

  /**
   * Process one pose-analysis frame and trigger at most one appropriate voice cue.
   * Safe against low-confidence/invalid tracking and duplicate frame spam.
   *
   * @param {object} frame
   * @returns {string|null} Cue text spoken (if any)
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
      this.targetHoldFrames = 0;
      this.fastSpeedFrames = 0;
      this.prevValidAngle = null;
      this.prevValidAngleAt = null;
      this.lowConfidenceFrames += 1;

      if (
        this.lowConfidenceFrames >= this.options.trackingLossConfirmFrames &&
        this.cues.lowConfidence
      ) {
        const spoke = this.speakCue(this.cues.lowConfidence, VOICE_PRIORITY.TRACKING, {
          key: 'tracking:lowConfidence',
          cooldownMs: this.options.trackingCooldownMs,
          lang: this.resolvedLanguage,
          englishFallback: this.englishCues?.lowConfidence,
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
          this.hasAnnouncedHoldInCycle = false;
          const spokeSet = this.announceSetCompleted(currentSet, { now });
          if (spokeSet) return this.cues.setCompleted;
        }
      }

      const repKey = `${currentSet}:${repData.rep_count}`;
      if (this.hasCompletedRepSpeechKey !== repKey && this.cues.repCompleted) {
        this.hasCompletedRepSpeechKey = repKey;
        this.hasReachedTargetInCycle = false;
        this.hasAnnouncedHoldInCycle = false;
        const spoke = this.speakCue(this.cues.repCompleted, VOICE_PRIORITY.REP_COMPLETED, {
          key: `rep:${repKey}`,
          cooldownMs: 0,
          interrupt: true,
          lang: this.resolvedLanguage,
          englishFallback: this.englishCues?.repCompleted,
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
        const fallbackList = Array.isArray(this.englishCues?.posture) ? this.englishCues.posture : [];
        if (postureList.length > 0) {
          const idx = this.postureAlertIndex % postureList.length;
          const resolvedCue =
            this.resolvedLanguage === 'te'
              ? resolvePostureCueText(analysis.postureAlert, this.exerciseSlug, 'te') || postureList[idx]
              : postureList[idx];
          const enFallback =
            resolvePostureCueText(analysis.postureAlert, this.exerciseSlug, 'en') || fallbackList[idx] || postureList[idx];

          const spoke = this.speakCue(resolvedCue, VOICE_PRIORITY.POSTURE, {
            key: `posture:${this.exerciseSlug}`,
            cooldownMs: this.options.postureCooldownMs,
            lang: this.resolvedLanguage,
            englishFallback: enFallback,
            now,
          });
          if (spoke) {
            this.postureAlertIndex += 1;
            this.postureAlertFrames = 0;
            return resolvedCue;
          }
        }
      }
    } else {
      this.postureAlertFrames = 0;
    }

    // 4. Excess movement speed guard (measured angular velocity over real timestamps)
    const currentAngle = typeof analysis.angle === 'number' ? analysis.angle : null;
    if (currentAngle !== null && this.prevValidAngle !== null && this.prevValidAngleAt !== null) {
      const dtSec = (now - this.prevValidAngleAt) / 1000;
      if (dtSec >= 0.04 && dtSec <= 0.6) {
        const angularSpeed = Math.abs(currentAngle - this.prevValidAngle) / dtSec;
        if (angularSpeed > this.options.maxAngularSpeedDegPerSec) {
          this.fastSpeedFrames += 1;
          if (this.fastSpeedFrames >= this.options.speedConfirmFrames && this.cues.speedWarning) {
            const spokeSpeed = this.speakCue(this.cues.speedWarning, VOICE_PRIORITY.POSTURE, {
              key: `speed:${this.exerciseSlug}`,
              cooldownMs: this.options.postureCooldownMs,
              lang: this.resolvedLanguage,
              englishFallback: this.englishCues?.speedWarning,
              now,
            });
            if (spokeSpeed) {
              this.fastSpeedFrames = 0;
              this.prevValidAngle = currentAngle;
              this.prevValidAngleAt = now;
              return this.cues.speedWarning;
            }
          }
        } else {
          this.fastSpeedFrames = 0;
        }
      } else {
        this.fastSpeedFrames = 0;
      }
    }
    if (currentAngle !== null) {
      this.prevValidAngle = currentAngle;
      this.prevValidAngleAt = now;
    }

    // 5. Meaningful movement phase transitions
    const state = analysis.state;
    if (state === MOVEMENT_STATES.TARGET) {
      this.hasReachedTargetInCycle = true;
      this.targetHoldFrames += 1;
    } else {
      this.targetHoldFrames = 0;
      if (state === MOVEMENT_STATES.START) {
        this.hasReachedTargetInCycle = false;
        this.hasAnnouncedHoldInCycle = false;
      }
    }

    if (
      state === MOVEMENT_STATES.TARGET &&
      !this.hasAnnouncedHoldInCycle &&
      this.targetHoldFrames >= this.options.holdConfirmFrames &&
      this.cues.target
    ) {
      const spokeTarget = this.speakCue(this.cues.target, VOICE_PRIORITY.PHASE, {
        key: `phase:target:${this.exerciseSlug}`,
        cooldownMs: this.options.phaseCooldownMs,
        lang: this.resolvedLanguage,
        englishFallback: this.englishCues?.target,
        now,
      });
      if (spokeTarget) {
        this.hasAnnouncedHoldInCycle = true;
        return this.cues.target;
      }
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
            lang: this.resolvedLanguage,
            englishFallback: this.englishCues?.moving,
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
            lang: this.resolvedLanguage,
            englishFallback: this.englishCues?.returning,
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

/**
 * Bilingual Two-Way Speech Recognition Service (English & Telugu)
 *
 * Uses the browser's built-in Web Speech API (SpeechRecognition / webkitSpeechRecognition)
 * without touching navigator.mediaDevices.getUserMedia so camera lifecycle remains untouched.
 */

export const VOICE_COMMANDS = {
  PAIN_ALERT: 'PAIN_ALERT',
  STOP_EXERCISE: 'STOP_EXERCISE',
  PAUSE_EXERCISE: 'PAUSE_EXERCISE',
  REST_REQUEST: 'REST_REQUEST',
  RESUME_EXERCISE: 'RESUME_EXERCISE',
  START_EXERCISE: 'START_EXERCISE',
  SWITCH_TO_TELUGU: 'SWITCH_TO_TELUGU',
  SWITCH_TO_ENGLISH: 'SWITCH_TO_ENGLISH',
  REPEAT_INSTRUCTION: 'REPEAT_INSTRUCTION',
  REPS_REMAINING: 'REPS_REMAINING',
  EXPLAIN_EXERCISE: 'EXPLAIN_EXERCISE',
  WHEN_TO_REST: 'WHEN_TO_REST',
  UNKNOWN: 'UNKNOWN',
};

export const RECOGNITION_STATUS = {
  IDLE: 'idle',
  LISTENING: 'listening',
  PAUSED_FOR_TTS: 'paused_for_tts',
  UNSUPPORTED: 'unsupported',
  PERMISSION_DENIED: 'permission_denied',
  ERROR: 'error',
};

const TELUGU_UNICODE_REGEX = /[\u0C00-\u0C7F]/;

const DEFAULT_LANGUAGE_TAGS = {
  en: 'en-IN',
  te: 'te-IN',
  auto: 'en-IN',
};

/**
 * Exact phrases & keyword clusters mapped to canonical commands.
 * Includes English, Telugu Unicode script, and common Latin transliterations.
 */
const COMMAND_PHRASE_MAP = [
  // Safety-highest priority: Pain / Discomfort
  {
    command: VOICE_COMMANDS.PAIN_ALERT,
    phrases: [
      'pain', 'it hurts', 'i have pain', 'shoulder hurts', 'hurting', 'aching', 'discomfort',
      'my shoulder pains', 'sharp pain', 'feeling pain',
      'నొప్పి', 'నొప్పిగా ఉంది', 'నాకు నొప్పి', 'భుజం నొప్పి', 'నొస్తుంది',
      'noppi', 'naaku noppi', 'noppi ga undi', 'noppiga undi', 'noppi vastundi', 'bhujam noppi',
    ],
  },
  // Stop exercise
  {
    command: VOICE_COMMANDS.STOP_EXERCISE,
    phrases: [
      'stop', 'stop exercise', 'stop session', 'end exercise', 'quit exercise', 'finish exercise',
      'ఆపండి', 'ఆపు', 'వ్యాయామం ఆపండి', 'చాలు',
      'aapandi', 'apandi', 'aapu', 'stop cheyandi', 'stop cheyyandi', 'aapeyandi', 'chaalu',
    ],
  },
  // Pause exercise
  {
    command: VOICE_COMMANDS.PAUSE_EXERCISE,
    phrases: [
      'pause', 'pause exercise', 'hold on', 'wait a moment', 'freeze',
      'పాజ్', 'కొంచెం ఆగండి', 'ఆగండి',
      'aagandi', 'agandi', 'pause cheyandi', 'pause cheyyandi', 'konchem aagandi',
    ],
  },
  // Rest request (distinct from "when is my rest?" question)
  {
    command: VOICE_COMMANDS.REST_REQUEST,
    phrases: [
      'i need rest', 'take a rest', 'take rest', 'rest now', 'need a break', 'i am tired', 'tired',
      'విశ్రాంతి', 'విశ్రాంతి కావాలి', 'అలసటగా ఉంది', 'రెస్ట్ కావాలి',
      'rest kavali', 'naaku rest kavali', 'visranthi', 'vishranthi kavali', 'alasata', 'konchem rest',
    ],
  },
  // Language switches
  {
    command: VOICE_COMMANDS.SWITCH_TO_TELUGU,
    phrases: [
      'speak telugu', 'speak in telugu', 'switch to telugu', 'telugu', 'telugu please',
      'తెలుగు', 'తెలుగులో చెప్పండి', 'తెలుగులో మాట్లాడండి',
      'telugu lo cheppandi', 'telugu lo matladandi', 'telugulo cheppandi', 'telugu mode',
    ],
  },
  {
    command: VOICE_COMMANDS.SWITCH_TO_ENGLISH,
    phrases: [
      'speak english', 'speak in english', 'switch to english', 'english', 'english please',
      'ఇంగ్లీష్', 'ఇంగ్లీష్ లో చెప్పండి', 'ఇంగ్లీషులో చెప్పండి',
      'english lo cheppandi', 'englishlo cheppandi', 'english mode',
    ],
  },
  // Resume / Continue
  {
    command: VOICE_COMMANDS.RESUME_EXERCISE,
    phrases: [
      'resume', 'resume exercise', 'continue', 'keep going', 'im ready', "i'm ready", 'carry on',
      'కొనసాగించండి', 'మళ్ళీ మొదలుపెట్టండి',
      'continue cheyandi', 'continue cheyyandi', 'malli continue', 'konasaginchandi', 'resume cheyandi',
    ],
  },
  // Start
  {
    command: VOICE_COMMANDS.START_EXERCISE,
    phrases: [
      'start', 'start exercise', 'begin', 'begin exercise', 'lets start', "let's start",
      'ప్రారంభించండి', 'మొదలుపెట్టండి',
      'start cheyandi', 'start cheyyandi', 'modalupettandi', 'prarambhinchandi',
    ],
  },
  // Repeat instruction
  {
    command: VOICE_COMMANDS.REPEAT_INSTRUCTION,
    phrases: [
      'repeat', 'repeat instruction', 'say again', 'say that again', 'pardon', 'again please',
      'మళ్ళీ చెప్పండి', 'ఇంకోసారి చెప్పండి',
      'malli cheppandi', 'inkosari cheppandi', 'repeat cheyandi', 'malli cheppu',
    ],
  },
  // Conversational: When to rest (check BEFORE general rest or reps)
  {
    command: VOICE_COMMANDS.WHEN_TO_REST,
    phrases: [
      'when do i rest', 'when can i rest', 'when should i rest', 'when is rest', 'how long until rest',
      'ఎప్పుడు విశ్రాంతి', 'రెస్ట్ ఎప్పుడు',
      'eppudu rest', 'rest eppudu', 'eppudu vishranthi', 'eppudu visranthi',
    ],
  },
  // Conversational: How many reps left
  {
    command: VOICE_COMMANDS.REPS_REMAINING,
    phrases: [
      'how many reps', 'how many reps left', 'reps remaining', 'reps left', 'how many more', 'remaining repetitions',
      'ఎన్ని మిగిలాయి', 'ఇంకా ఎన్ని', 'ఎన్ని రెప్స్ ఉన్నాయి',
      'enni migilayi', 'inka enni', 'enni reps', 'enni repetitions migilayi', 'inni migilayi',
    ],
  },
  // Conversational: Explain exercise / how am I doing
  {
    command: VOICE_COMMANDS.EXPLAIN_EXERCISE,
    phrases: [
      'explain exercise', 'what exercise is this', 'how to do this', 'instructions', 'why this exercise',
      'how am i doing', 'check my form', 'my form', 'posture check',
      'ఈ వ్యాయామం ఏంటి', 'ఎలా చేయాలి', 'వివరించండి',
      'ela cheyali', 'ela cheyyali', 'ee exercise enti', 'vivarinchandi', 'naa form ela undi',
    ],
  },
];

// Fuzzy phonetic token anchors for ASR tolerance (single clear keyword fallback)
const FUZZY_KEYWORDS = [
  { command: VOICE_COMMANDS.PAIN_ALERT, tokens: ['noppi', 'hurt', 'hurts', 'pain', 'aching', 'నొప్పి'] },
  { command: VOICE_COMMANDS.SWITCH_TO_TELUGU, tokens: ['telugu', 'తెలుగు'] },
  { command: VOICE_COMMANDS.SWITCH_TO_ENGLISH, tokens: ['english', 'ఇంగ్లీష్', 'ఇంగ్లీషు'] },
  { command: VOICE_COMMANDS.WHEN_TO_REST, tokens: ['eppudu', 'ఎప్పుడు'] },
  { command: VOICE_COMMANDS.REPS_REMAINING, tokens: ['enni', 'remaining', 'left', 'ఎన్ని'] },
  { command: VOICE_COMMANDS.REPEAT_INSTRUCTION, tokens: ['repeat', 'malli', 'inkosari', 'మళ్ళీ'] },
  { command: VOICE_COMMANDS.STOP_EXERCISE, tokens: ['aapandi', 'apandi', 'chaalu', 'ఆపండి', 'చాలు'] },
  { command: VOICE_COMMANDS.PAUSE_EXERCISE, tokens: ['pause', 'aagandi', 'agandi', 'ఆగండి'] },
  { command: VOICE_COMMANDS.RESUME_EXERCISE, tokens: ['resume', 'continue', 'కొనసాగించండి'] },
  { command: VOICE_COMMANDS.START_EXERCISE, tokens: ['start', 'begin', 'modalupettandi', 'ప్రారంభించండి'] },
  { command: VOICE_COMMANDS.REST_REQUEST, tokens: ['rest', 'break', 'tired', 'విశ్రాంతి'] },
  { command: VOICE_COMMANDS.EXPLAIN_EXERCISE, tokens: ['explain', 'instructions', 'form', 'ఎలా'] },
];

function getDefaultRuntime() {
  return typeof window !== 'undefined' ? window : null;
}

export function getSpeechRecognitionConstructor(runtime = getDefaultRuntime()) {
  if (!runtime) return null;
  return runtime.SpeechRecognition || runtime.webkitSpeechRecognition || null;
}

export function isSpeechRecognitionSupported(runtime = getDefaultRuntime()) {
  return Boolean(getSpeechRecognitionConstructor(runtime));
}

export function normalizeTranscript(raw) {
  if (typeof raw !== 'string') return '';
  return raw
    .trim()
    .toLowerCase()
    .replace(/[.,!?;:'"()[\]{}]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function detectTranscriptLanguage(raw, fallbackLang = 'en') {
  if (typeof raw !== 'string' || !raw.trim()) {
    return fallbackLang === 'te' ? 'te' : 'en';
  }
  if (TELUGU_UNICODE_REGEX.test(raw)) {
    return 'te';
  }
  const normalized = normalizeTranscript(raw);
  const transliteratedMarkers = [
    'noppi', 'naaku', 'aapandi', 'aapandhi', 'apandi', 'apandhi', 'aapu', 'aagandi', 'agandi',
    'cheppandi', 'cheppandhi', 'cheyandi', 'cheyyandi', 'kavali', 'migilayi', 'enni',
    'eppudu', 'malli', 'inkosari', 'ela', 'konchem', 'visranthi', 'vishranthi',
    'chaalu', 'bhujam', 'telugu lo', 'english lo', 'modalupettandi',
  ];
  if (transliteratedMarkers.some((marker) => normalized.includes(marker))) {
    return 'te';
  }
  return fallbackLang === 'te' ? 'te' : 'en';
}

function levenshteinDistance(a, b) {
  if (a === b) return 0;
  if (!a.length) return b.length;
  if (!b.length) return a.length;

  const matrix = Array.from({ length: a.length + 1 }, (_, i) => [i]);
  for (let j = 0; j <= b.length; j += 1) {
    matrix[0][j] = j;
  }
  for (let i = 1; i <= a.length; i += 1) {
    for (let j = 1; j <= b.length; j += 1) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      matrix[i][j] = Math.min(
        matrix[i - 1][j] + 1,
        matrix[i][j - 1] + 1,
        matrix[i - 1][j - 1] + cost
      );
    }
  }
  return matrix[a.length][b.length];
}

/**
 * Maps a raw speech transcript (English, Telugu script, or Latin transliteration)
 * to a canonical VoiceCommand object.
 */
export function parseVoiceCommand(rawTranscript, preferredLang = 'en') {
  const normalized = normalizeTranscript(rawTranscript);
  const detectedLang = detectTranscriptLanguage(rawTranscript, preferredLang);

  if (!normalized) {
    return {
      command: VOICE_COMMANDS.UNKNOWN,
      confidence: 0,
      transcript: '',
      detectedLang,
      matchedPhrase: null,
    };
  }

  // Pass 1: Direct phrase inclusion (ordered by safety priority)
  for (const entry of COMMAND_PHRASE_MAP) {
    for (const phrase of entry.phrases) {
      const normPhrase = normalizeTranscript(phrase);
      if (
        normalized === normPhrase
        || normalized.includes(` ${normPhrase} `)
        || normalized.startsWith(`${normPhrase} `)
        || normalized.endsWith(` ${normPhrase}`)
        || (normPhrase.length >= 5 && normalized.includes(normPhrase))
      ) {
        return {
          command: entry.command,
          confidence: 0.95,
          transcript: rawTranscript.trim(),
          detectedLang,
          matchedPhrase: phrase,
        };
      }
    }
  }

  // Pass 2: Token-level + bounded Levenshtein fuzzy match (tolerates minor ASR misspellings like "apandi"/"aapandhi")
  const telFuzzyTokens = new Set([
    'noppi', 'telugu', 'eppudu', 'enni', 'malli', 'inkosari',
    'aapandi', 'apandi', 'chaalu', 'aagandi', 'agandi', 'modalupettandi',
  ]);
  const tokens = normalized.split(' ');
  for (const group of FUZZY_KEYWORDS) {
    for (const token of tokens) {
      if (token.length < 3) continue;
      for (const keyword of group.tokens) {
        const dist = levenshteinDistance(token, keyword);
        const maxDist = keyword.length >= 6 ? 2 : keyword.length >= 4 ? 1 : 0;
        if (dist <= maxDist) {
          return {
            command: group.command,
            confidence: dist === 0 ? 0.85 : 0.72,
            transcript: rawTranscript.trim(),
            detectedLang: telFuzzyTokens.has(keyword) || TELUGU_UNICODE_REGEX.test(keyword) ? 'te' : detectedLang,
            matchedPhrase: keyword,
          };
        }
      }
    }
  }

  return {
    command: VOICE_COMMANDS.UNKNOWN,
    confidence: 0.25,
    transcript: rawTranscript.trim(),
    detectedLang,
    matchedPhrase: null,
  };
}

/**
 * Manages live two-way browser SpeechRecognition lifecycle cleanly:
 * - Supports en, te, auto language modes
 * - Pauses recognition while TTS is speaking to suppress acoustic echo
 * - Handles permission denial, no-speech timeouts, and unsupported browsers safely
 */
export class VoiceCommandListener {
  constructor(options = {}) {
    this.runtime = options.runtime || getDefaultRuntime();
    this.languageMode = options.languageMode || 'auto';
    this.onCommand = options.onCommand || (() => {});
    this.onStatusChange = options.onStatusChange || (() => {});
    this.onError = options.onError || (() => {});
    this.onTranscript = options.onTranscript || (() => {});

    this.status = isSpeechRecognitionSupported(this.runtime)
      ? RECOGNITION_STATUS.IDLE
      : RECOGNITION_STATUS.UNSUPPORTED;
    this.recognition = null;
    this.wantsListening = false;
    this.pausedForTts = false;
    this.lastError = null;
    this._lastCommandAt = 0;
    this._lastCommandKey = '';
  }

  getRecognitionLangTag() {
    if (this.languageMode === 'te') return DEFAULT_LANGUAGE_TAGS.te;
    if (this.languageMode === 'en') return DEFAULT_LANGUAGE_TAGS.en;
    return DEFAULT_LANGUAGE_TAGS.auto;
  }

  setLanguageMode(mode) {
    const valid = mode === 'en' || mode === 'te' || mode === 'auto' ? mode : 'auto';
    if (this.languageMode === valid) return;
    this.languageMode = valid;
    if (this.recognition) {
      this.recognition.lang = this.getRecognitionLangTag();
      if (this.wantsListening && !this.pausedForTts) {
        this._restartRecognition();
      }
    }
  }

  _setStatus(nextStatus, errorMessage = null) {
    this.status = nextStatus;
    this.lastError = errorMessage;
    this.onStatusChange({ status: nextStatus, error: errorMessage });
  }

  start() {
    const SpeechRecCtor = getSpeechRecognitionConstructor(this.runtime);
    if (!SpeechRecCtor) {
      this._setStatus(
        RECOGNITION_STATUS.UNSUPPORTED,
        'Voice commands are not supported in this browser. Use the quick buttons or a Chrome/Edge browser.'
      );
      return false;
    }

    this.wantsListening = true;
    this.pausedForTts = false;
    this._createAndStartRecognition(SpeechRecCtor);
    return true;
  }

  stop() {
    this.wantsListening = false;
    this.pausedForTts = false;
    this._stopActiveInstance();
    if (this.status !== RECOGNITION_STATUS.UNSUPPORTED) {
      this._setStatus(RECOGNITION_STATUS.IDLE, null);
    }
  }

  pauseForTts() {
    if (!this.wantsListening || this.pausedForTts) return;
    this.pausedForTts = true;
    this._stopActiveInstance();
    if (this.status === RECOGNITION_STATUS.LISTENING) {
      this._setStatus(RECOGNITION_STATUS.PAUSED_FOR_TTS, null);
    }
  }

  resumeAfterTts() {
    if (!this.wantsListening || !this.pausedForTts) return;
    this.pausedForTts = false;
    const SpeechRecCtor = getSpeechRecognitionConstructor(this.runtime);
    if (SpeechRecCtor) {
      this._createAndStartRecognition(SpeechRecCtor);
    }
  }

  _stopActiveInstance() {
    if (!this.recognition) return;
    try {
      this.recognition.onresult = null;
      this.recognition.onerror = null;
      this.recognition.onend = null;
      this.recognition.onstart = null;
      if (typeof this.recognition.stop === 'function') {
        this.recognition.stop();
      }
    } catch {
      // Ignore already-stopped recognition errors
    }
    this.recognition = null;
  }

  _restartRecognition() {
    const SpeechRecCtor = getSpeechRecognitionConstructor(this.runtime);
    if (!SpeechRecCtor) return;
    this._stopActiveInstance();
    this._createAndStartRecognition(SpeechRecCtor);
  }

  _createAndStartRecognition(SpeechRecCtor) {
    this._stopActiveInstance();
    try {
      const rec = new SpeechRecCtor();
      rec.lang = this.getRecognitionLangTag();
      rec.continuous = true;
      rec.interimResults = false;
      rec.maxAlternatives = 3;

      rec.onstart = () => {
        this._setStatus(RECOGNITION_STATUS.LISTENING, null);
      };

      rec.onresult = (event) => {
        if (this.pausedForTts) return;
        const resultIndex = event?.resultIndex ?? 0;
        const result = event?.results?.[resultIndex];
        if (!result || result.isFinal === false) return;

        // Evaluate all alternatives and prefer the highest-priority valid command
        let bestParsed = null;
        for (let i = 0; i < result.length; i += 1) {
          const altTranscript = result[i]?.transcript || '';
          const parsed = parseVoiceCommand(altTranscript, this.languageMode === 'te' ? 'te' : 'en');
          if (!bestParsed || (bestParsed.command === VOICE_COMMANDS.UNKNOWN && parsed.command !== VOICE_COMMANDS.UNKNOWN)) {
            bestParsed = parsed;
          }
          if (parsed.command !== VOICE_COMMANDS.UNKNOWN) {
            break;
          }
        }

        if (!bestParsed || !bestParsed.transcript) return;
        this.onTranscript(bestParsed);

        // Cooldown duplicate identical command within 1200ms
        const now = Date.now();
        const dedupeKey = `${bestParsed.command}:${bestParsed.transcript}`;
        if (dedupeKey === this._lastCommandKey && now - this._lastCommandAt < 1200) {
          return;
        }
        this._lastCommandKey = dedupeKey;
        this._lastCommandAt = now;

        this.onCommand(bestParsed);
      };

      rec.onerror = (event) => {
        const errCode = event?.error || 'unknown';
        if (errCode === 'not-allowed' || errCode === 'service-not-allowed') {
          this.wantsListening = false;
          this._setStatus(
            RECOGNITION_STATUS.PERMISSION_DENIED,
            'Microphone access was denied. Enable microphone permission in your browser settings or use the quick buttons.'
          );
          this.onError({ code: errCode, message: this.lastError });
          return;
        }
        if (errCode === 'no-speech' || errCode === 'aborted') {
          // Benign timeouts; let onend restart if user still wants listening
          return;
        }
        const msg = errCode === 'audio-capture'
          ? 'No active microphone was detected on this device.'
          : errCode === 'network'
            ? 'Voice recognition service is temporarily unreachable.'
            : `Voice recognition encountered an issue (${errCode}).`;
        this._setStatus(RECOGNITION_STATUS.ERROR, msg);
        this.onError({ code: errCode, message: msg });
      };

      rec.onend = () => {
        this.recognition = null;
        if (this.wantsListening && !this.pausedForTts && this.status !== RECOGNITION_STATUS.PERMISSION_DENIED) {
          // Restart continuous listening cleanly
          this._createAndStartRecognition(SpeechRecCtor);
        } else if (!this.wantsListening && this.status === RECOGNITION_STATUS.LISTENING) {
          this._setStatus(RECOGNITION_STATUS.IDLE, null);
        }
      };

      this.recognition = rec;
      rec.start();
    } catch (err) {
      this.wantsListening = false;
      const message = err?.message || 'Unable to start microphone voice recognition.';
      this._setStatus(RECOGNITION_STATUS.ERROR, message);
      this.onError({ code: 'start_failed', message });
    }
  }

  dispose() {
    this.stop();
  }
}

export function createVoiceCommandListener(options = {}) {
  return new VoiceCommandListener(options);
}

export default {
  VOICE_COMMANDS,
  RECOGNITION_STATUS,
  getSpeechRecognitionConstructor,
  isSpeechRecognitionSupported,
  normalizeTranscript,
  detectTranscriptLanguage,
  parseVoiceCommand,
  VoiceCommandListener,
  createVoiceCommandListener,
};

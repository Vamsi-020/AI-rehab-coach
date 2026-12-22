/**
 * Bilingual Two-Way AI Rehabilitation Voice Coach Tests (English & Telugu)
 *
 * Covers:
 * - English & Telugu (Unicode + Romanized) voice command parsing and fuzzy matching
 * - Strict Telugu TTS safety (never speaks Telugu text with an English voice)
 * - English & Telugu device voice availability detection
 * - Voice priority queue, safety interruption, echo suppression, speed/volume bounds
 * - Conversational Q&A (reps remaining, rest schedule, explain exercise) without diagnosis
 * - Permissions-Policy header allowing same-origin microphone for SpeechRecognition
 * - ExerciseSessionPage bilingual two-way coach UI wiring & pain safety lock guards
 */

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

import {
  VOICE_COMMANDS,
  RECOGNITION_STATUS,
  isSpeechRecognitionSupported,
  parseVoiceCommand,
  detectTranscriptLanguage,
  createVoiceCommandListener,
} from '../services/speechRecognitionService.js';
import {
  VOICE_PRIORITY,
  selectVoiceForLanguage,
  getVoiceAvailability,
  getVoiceCuesForExercise,
  createVoiceGuidanceEngine,
} from '../services/voiceGuidanceService.js';
import {
  BILINGUAL_GENERAL_CUES,
  BILINGUAL_EXERCISE_CUES,
  resolvePostureCueText,
  buildConversationalResponse,
} from '../services/bilingualCoachContent.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

function createMockTtsRuntime(voices = []) {
  const spoken = [];
  let cancelCount = 0;

  class MockUtterance {
    constructor(text) {
      this.text = text;
      this.lang = '';
      this.rate = 1;
      this.pitch = 1;
      this.volume = 1;
      this.voice = null;
      this.onstart = null;
      this.onend = null;
      this.onerror = null;
    }
  }

  return {
    spoken,
    get cancelCount() {
      return cancelCount;
    },
    SpeechSynthesisUtterance: MockUtterance,
    speechSynthesis: {
      speaking: false,
      pending: false,
      getVoices: () => voices,
      speak: (utt) => {
        spoken.push(utt);
      },
      cancel: () => {
        cancelCount += 1;
      },
      addEventListener: () => {},
      removeEventListener: () => {},
    },
  };
}

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed += 1;
  } catch (err) {
    console.error(`FAIL: ${name}`);
    console.error(err);
    process.exit(1);
  }
}

console.log('\nRunning Bilingual Two-Way Voice Coach Tests...');

// 1. Speech Recognition Command Parsing (English, Telugu Unicode, Romanized Telugu)
test('Parses English commands accurately', () => {
  assert.strictEqual(parseVoiceCommand('Stop exercise').command, VOICE_COMMANDS.STOP_EXERCISE);
  assert.strictEqual(parseVoiceCommand('Pause').command, VOICE_COMMANDS.PAUSE_EXERCISE);
  assert.strictEqual(parseVoiceCommand('Resume exercise').command, VOICE_COMMANDS.RESUME_EXERCISE);
  assert.strictEqual(parseVoiceCommand('How many reps left').command, VOICE_COMMANDS.REPS_REMAINING);
  assert.strictEqual(parseVoiceCommand('My shoulder hurts, pain').command, VOICE_COMMANDS.PAIN_ALERT);
  assert.strictEqual(parseVoiceCommand('When do I rest').command, VOICE_COMMANDS.WHEN_TO_REST);
  assert.strictEqual(parseVoiceCommand('Repeat instruction').command, VOICE_COMMANDS.REPEAT_INSTRUCTION);
  assert.strictEqual(parseVoiceCommand('Switch to Telugu').command, VOICE_COMMANDS.SWITCH_TO_TELUGU);
});

test('Parses Telugu Unicode script commands accurately', () => {
  const pain = parseVoiceCommand('నాకు భుజం నొప్పిగా ఉంది');
  assert.strictEqual(pain.command, VOICE_COMMANDS.PAIN_ALERT);
  assert.strictEqual(pain.detectedLang, 'te');

  assert.strictEqual(parseVoiceCommand('వ్యాయామం ఆపండి').command, VOICE_COMMANDS.STOP_EXERCISE);
  assert.strictEqual(parseVoiceCommand('విశ్రాంతి కావాలి').command, VOICE_COMMANDS.REST_REQUEST);
  assert.strictEqual(parseVoiceCommand('మళ్ళీ చెప్పండి').command, VOICE_COMMANDS.REPEAT_INSTRUCTION);
  assert.strictEqual(parseVoiceCommand('ఇంకా ఎన్ని రెప్స్ ఉన్నాయి').command, VOICE_COMMANDS.REPS_REMAINING);
});

test('Parses Romanized Telugu and fuzzy mispronunciations accurately', () => {
  const stop = parseVoiceCommand('Apandi please');
  assert.strictEqual(stop.command, VOICE_COMMANDS.STOP_EXERCISE);
  assert.strictEqual(stop.detectedLang, 'te');

  assert.strictEqual(parseVoiceCommand('Naaku noppi ga undi').command, VOICE_COMMANDS.PAIN_ALERT);
  assert.strictEqual(parseVoiceCommand('Naaku rest kavali').command, VOICE_COMMANDS.REST_REQUEST);
  assert.strictEqual(parseVoiceCommand('Enni repetitions migilayi').command, VOICE_COMMANDS.REPS_REMAINING);
  assert.strictEqual(parseVoiceCommand('Telugu lo cheppandi').command, VOICE_COMMANDS.SWITCH_TO_TELUGU);
  assert.strictEqual(parseVoiceCommand('Malli cheppandi').command, VOICE_COMMANDS.REPEAT_INSTRUCTION);
  assert.strictEqual(detectTranscriptLanguage('aapandhi'), 'te');
  assert.strictEqual(parseVoiceCommand('aapandhi').command, VOICE_COMMANDS.STOP_EXERCISE);
});

// 2. Strict Telugu TTS voice selection & fallback protection
test('selectVoiceForLanguage never returns an English voice for Telugu requests', () => {
  const enOnlyVoices = [
    { name: 'Microsoft David', lang: 'en-US', localService: true },
    { name: 'Google UK English', lang: 'en-GB', localService: false },
  ];
  const teResult = selectVoiceForLanguage(enOnlyVoices, 'te');
  assert.strictEqual(teResult.available, false);
  assert.strictEqual(teResult.voice, null);

  const mixedVoices = [
    ...enOnlyVoices,
    { name: 'Google Telugu', lang: 'te-IN', localService: false },
  ];
  const teAvailable = selectVoiceForLanguage(mixedVoices, 'te');
  assert.strictEqual(teAvailable.available, true);
  assert.strictEqual(teAvailable.voice.name, 'Google Telugu');

  const avail = getVoiceAvailability(createMockTtsRuntime(enOnlyVoices));
  assert.strictEqual(avail.enAvailable, true);
  assert.strictEqual(avail.teAvailable, false);
});

test('Telugu TTS never sends Telugu script to an English SpeechSynthesisVoice', () => {
  const enOnlyVoices = [{ name: 'Microsoft Aria', lang: 'en-US', default: true }];
  const runtime = createMockTtsRuntime(enOnlyVoices);
  const captions = [];

  const engine = createVoiceGuidanceEngine('shoulder-abduction-scapular', {
    runtime,
    languageMode: 'te',
    onCaption: (cap) => captions.push(cap),
  });
  engine.setEnabled(true, { announceOnEnable: true, now: 1000 });

  assert.ok(captions.length >= 1);
  assert.strictEqual(captions[0].lang, 'te');
  assert.strictEqual(captions[0].fallback, true);
  assert.ok(/[\u0C00-\u0C7F]/.test(captions[0].text), 'Caption should show Telugu text visually');

  // Spoken utterance must NOT contain Telugu Unicode characters
  assert.ok(runtime.spoken.length >= 1);
  for (const utt of runtime.spoken) {
    assert.strictEqual(
      /[\u0C00-\u0C7F]/.test(utt.text),
      false,
      `English voice must never receive Telugu text, got: ${utt.text}`
    );
  }
});

test('Telugu TTS speaks genuine Telugu text when te-IN voice exists on device', () => {
  const voices = [
    { name: 'Microsoft Aria', lang: 'en-US', default: true },
    { name: 'Microsoft Shruti - Telugu', lang: 'te-IN', localService: true },
  ];
  const runtime = createMockTtsRuntime(voices);

  const engine = createVoiceGuidanceEngine('shoulder-abduction-scapular', {
    runtime,
    languageMode: 'te',
  });
  engine.setEnabled(true, { announceOnEnable: true, now: 2000 });

  assert.strictEqual(runtime.spoken.length, 1);
  assert.strictEqual(runtime.spoken[0].voice.lang, 'te-IN');
  assert.ok(/[\u0C00-\u0C7F]/.test(runtime.spoken[0].text));
});

test('Active glute-bridge-pelvic-tilt exercise emits Telugu cues and async voiceschanged picks up te-IN voice', () => {
  const gluteCuesTe = getVoiceCuesForExercise('glute-bridge-pelvic-tilt', 'te', {
    exerciseIsActive: true,
  });
  assert.ok(gluteCuesTe && /[\u0C00-\u0C7F]/.test(gluteCuesTe.prepare), 'glute-bridge-pelvic-tilt must return Telugu prepare cue');
  assert.ok(/[\u0C00-\u0C7F]/.test(gluteCuesTe.moving), 'glute-bridge-pelvic-tilt must return Telugu moving cue');
  assert.ok(
    /[\u0C00-\u0C7F]/.test(resolvePostureCueText('Lift both hips evenly without tilting your pelvis.', 'glute-bridge-pelvic-tilt', 'te')),
    'glute-bridge posture alert must resolve to Telugu cue'
  );

  // Simulate Chrome/Edge asynchronous voiceschanged population
  let voices = [];
  const listeners = {};
  const spoken = [];
  class MockUtt {
    constructor(text) {
      this.text = text;
      this.lang = '';
      this.voice = null;
    }
  }
  const asyncRuntime = {
    SpeechSynthesisUtterance: MockUtt,
    speechSynthesis: {
      speaking: false,
      pending: false,
      getVoices: () => voices,
      speak: (u) => {
        spoken.push(u);
      },
      cancel: () => {},
      addEventListener: (ev, fn) => {
        listeners[ev] = listeners[ev] || [];
        listeners[ev].push(fn);
      },
      removeEventListener: () => {},
    },
  };

  let latestAvail = null;
  const engine = createVoiceGuidanceEngine('glute-bridge-pelvic-tilt', {
    runtime: asyncRuntime,
    exerciseIsActive: true,
    languageMode: 'te',
    onAvailabilityChange: (avail) => {
      latestAvail = avail;
    },
  });
  assert.strictEqual(latestAvail.teAvailable, false);

  // Now browser asynchronously loads te-IN voice and dispatches voiceschanged
  voices = [{ name: 'Microsoft Shruti Online (Natural) - Telugu (India)', lang: 'te-IN', localService: false }];
  (listeners.voiceschanged || []).forEach((fn) => fn());
  assert.strictEqual(latestAvail.teAvailable, true);

  engine.setEnabled(true, { announceOnEnable: true, now: 3000 });
  assert.strictEqual(spoken.length, 1);
  assert.strictEqual(spoken[0].lang, 'te-IN');
  assert.ok(/[\u0C00-\u0C7F]/.test(spoken[0].text), 'Async te-IN voice must receive Telugu text');

  engine.repeatLastInstruction(4500);
  assert.strictEqual(spoken.length, 2);
  assert.strictEqual(spoken[1].lang, 'te-IN');
  assert.ok(/[\u0C00-\u0C7F]/.test(spoken[1].text));
  engine.dispose();
});

// 3. Priority, Safety Interrupts, Echo Prevention & Rate/Volume Bounds
test('Safety alerts interrupt lower-priority phase speech immediately and honor speed/volume bounds', () => {
  const runtime = createMockTtsRuntime([{ name: 'EN Voice', lang: 'en-US' }]);
  const engine = createVoiceGuidanceEngine('shoulder-external-rotation', {
    runtime,
    languageMode: 'en',
  });

  engine.setRate(2.5);
  assert.strictEqual(engine.options.rate, 1.4);
  engine.setRate(0.2);
  assert.strictEqual(engine.options.rate, 0.7);
  engine.setVolume(1.5);
  assert.strictEqual(engine.options.volume, 1);

  engine.setEnabled(true, { announceOnEnable: true, now: 1000 });
  const cancelsBeforeSafety = runtime.cancelCount;

  assert.ok(VOICE_PRIORITY.SAFETY < VOICE_PRIORITY.USER_COMMAND);
  assert.ok(VOICE_PRIORITY.USER_COMMAND < VOICE_PRIORITY.SET_COMPLETED);
  const safetySpoke = engine.speakSafetyAlert('Please stop if pain increases.', { now: 1200 });
  assert.strictEqual(safetySpoke, true);
  assert.ok(runtime.cancelCount > cancelsBeforeSafety);
});

// 4. Two-Way Voice Command Listener Graceful Handling & Echo Suppression
test('VoiceCommandListener handles unsupported browsers and permission denied gracefully', () => {
  assert.strictEqual(isSpeechRecognitionSupported({}), false);

  const unsupportedListener = createVoiceCommandListener({ runtime: {} });
  const started = unsupportedListener.start();
  assert.strictEqual(started, false);
  assert.strictEqual(unsupportedListener.status, RECOGNITION_STATUS.UNSUPPORTED);

  let lastStatus = null;
  let capturedCmd = null;
  let recInstance = null;

  class MockSpeechRec {
    constructor() {
      recInstance = this;
      this.lang = '';
      this.continuous = false;
      this.interimResults = true;
      this.stopped = false;
    }
    start() {
      this.onstart?.();
    }
    stop() {
      this.stopped = true;
    }
  }

  const listener = createVoiceCommandListener({
    runtime: { SpeechRecognition: MockSpeechRec },
    languageMode: 'auto',
    onStatusChange: (s) => { lastStatus = s.status; },
    onCommand: (cmd) => { capturedCmd = cmd; },
  });

  assert.strictEqual(listener.start(), true);
  assert.strictEqual(lastStatus, RECOGNITION_STATUS.LISTENING);

  // Echo suppression during TTS
  listener.pauseForTts();
  assert.strictEqual(listener.status, RECOGNITION_STATUS.PAUSED_FOR_TTS);
  listener.resumeAfterTts();
  assert.strictEqual(listener.status, RECOGNITION_STATUS.LISTENING);

  // Simulate recognized Telugu speech result
  recInstance.onresult?.({
    resultIndex: 0,
    results: [{
      isFinal: true,
      length: 1,
      0: { transcript: 'నాకు నొప్పిగా ఉంది' },
    }],
  });
  assert.strictEqual(capturedCmd?.command, VOICE_COMMANDS.PAIN_ALERT);

  // Simulate permission denied
  recInstance.onerror?.({ error: 'not-allowed' });
  assert.strictEqual(listener.status, RECOGNITION_STATUS.PERMISSION_DENIED);
  assert.ok(listener.lastError.includes('Microphone access was denied'));
});

// 5. Bilingual Content & Conversational Non-Diagnostic Q&A
test('Conversational coach answers reps remaining and exercise explanation cleanly in EN & TE', () => {
  const enReps = buildConversationalResponse('REPS_REMAINING', {
    targetReps: 10,
    currentRepsInSet: 4,
    currentSet: 1,
    targetSets: 3,
  }, 'en');
  assert.ok(enReps.includes('6 repetitions remaining'));

  const teReps = buildConversationalResponse('REPS_REMAINING', {
    targetReps: 10,
    currentRepsInSet: 4,
    currentSet: 1,
    targetSets: 3,
  }, 'te');
  assert.ok(teReps.includes('6'));
  assert.ok(/[\u0C00-\u0C7F]/.test(teReps));

  const postureTe = resolvePostureCueText('Right shoulder shrug detected', 'shoulder-abduction-scapular', 'te');
  assert.ok(/[\u0C00-\u0C7F]/.test(postureTe));
  assert.ok(BILINGUAL_EXERCISE_CUES['shoulder-abduction-scapular'].te.prepare);
  assert.ok(BILINGUAL_EXERCISE_CUES['shoulder-external-rotation'].te.moving);
  assert.ok(getVoiceCuesForExercise('shoulder-abduction-scapular', 'te').repCompleted);
  assert.ok(BILINGUAL_GENERAL_CUES.te.painPause);
});

// 6. Permissions-Policy & Session UI Safety Lock Verification
test('Backend & Nginx allow same-origin microphone and ExerciseSessionPage preserves safety guards', () => {
  const middlewarePath = path.join(__dirname, '..', '..', '..', 'backend', 'app', 'core', 'middleware.py');
  const nginxPath = path.join(__dirname, '..', '..', '..', 'frontend', 'nginx.conf');
  const sessionPagePath = path.join(__dirname, '..', 'pages', 'ExerciseSessionPage.jsx');

  const middleware = fs.readFileSync(middlewarePath, 'utf-8');
  const nginx = fs.readFileSync(nginxPath, 'utf-8');
  const sessionPage = fs.readFileSync(sessionPagePath, 'utf-8');

  assert.ok(middleware.includes('microphone=(self)'));
  assert.ok(nginx.includes('microphone=(self)'));
  assert.ok(sessionPage.includes('Confirm Pain-Free to Resume'));
  assert.ok(sessionPage.includes('ai-voice-mic-toggle'));
  assert.ok(sessionPage.includes('handleTriggerPainSafetyLock'));
  assert.ok(!sessionPage.includes('getUserMedia({ audio'));
});

console.log(`SUCCESS: Bilingual Voice Coach Tests passed (${passed}/${passed})`);

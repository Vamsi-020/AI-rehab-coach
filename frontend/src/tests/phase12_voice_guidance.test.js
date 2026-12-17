/**
 * Phase 12 — Live AI Voice Guidance (English) Unit & Integration Tests.
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { MOVEMENT_STATES } from '../services/exerciseDefinitions.js';
import {
  VoiceGuidanceEngine,
  VOICE_PRIORITY,
  createVoiceGuidanceEngine,
  getVoiceCuesForExercise,
  isSpeechSynthesisSupported,
  selectEnglishVoice,
} from '../services/voiceGuidanceService.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

let passed = 0;
let failed = 0;

function assert(condition, label) {
  if (condition) {
    console.log(`  [PASS] ${label}`);
    passed++;
  } else {
    console.error(`  [FAIL] ${label}`);
    failed++;
  }
}

function createMockSpeechRuntime(voices = []) {
  const spoken = [];
  let cancelCount = 0;
  let speaking = false;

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

  const speechSynthesis = {
    get speaking() {
      return speaking;
    },
    pending: false,
    getVoices: () => voices,
    addEventListener: () => {},
    removeEventListener: () => {},
    speak(utterance) {
      speaking = true;
      spoken.push({
        text: utterance.text,
        lang: utterance.lang,
        voice: utterance.voice,
        rate: utterance.rate,
        utterance,
      });
      utterance.onstart?.();
    },
    cancel() {
      cancelCount += 1;
      speaking = false;
    },
    finishLast() {
      speaking = false;
      const last = spoken[spoken.length - 1];
      last?.utterance?.onend?.();
    },
  };

  return {
    runtime: {
      speechSynthesis,
      SpeechSynthesisUtterance: MockUtterance,
    },
    spoken,
    getCancelCount: () => cancelCount,
  };
}

console.log('\n--- Running Phase 12 Live AI Voice Guidance Tests ---\n');

// 1. Browser SpeechSynthesis detection & graceful unsupported fallback
console.log('1. Testing browser SpeechSynthesis detection and unsupported fallback...');
assert(isSpeechSynthesisSupported({}) === false, 'Empty runtime reports unsupported safely');
assert(isSpeechSynthesisSupported({ speechSynthesis: {} }) === false, 'Partial runtime reports unsupported safely');

const mockSupported = createMockSpeechRuntime();
assert(isSpeechSynthesisSupported(mockSupported.runtime) === true, 'Valid SpeechSynthesis runtime detected');

const unsupportedEngine = createVoiceGuidanceEngine('shoulder-abduction-scapular', { runtime: {} });
assert(unsupportedEngine.supported === false, 'Engine marks SpeechSynthesis unsupported cleanly');
assert(unsupportedEngine.enabled === false, 'Default voice guidance state is OFF');
assert(unsupportedEngine.setEnabled(true) === true, 'Toggling ON in unsupported browser does not throw');
assert(
  unsupportedEngine.processFrame({
    cameraStatus: 'active',
    isTracking: true,
    analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.9 },
    now: 2000,
  }) === null,
  'processFrame degrades gracefully to null when speech unsupported'
);
unsupportedEngine.dispose();

// 2. Natural English voice selection
console.log('2. Testing English voice filtering and selection...');
const sampleVoices = [
  { name: 'Google español', lang: 'es-ES', localService: false, default: false },
  { name: 'Microsoft Aria Online (Natural) - English (United States)', lang: 'en-US', localService: false, default: false },
  { name: 'English UK Male', lang: 'en-GB', localService: true, default: false },
];
const chosenVoice = selectEnglishVoice(sampleVoices);
assert(chosenVoice && chosenVoice.lang === 'en-US', 'Selects natural English voice over non-English voices');
assert(selectEnglishVoice([{ name: 'French', lang: 'fr-FR' }]) === null, 'Returns null when no English voice exists');

// 3. Default OFF & immediate cancel on OFF
console.log('3. Testing default OFF behavior and immediate cancel when switched OFF...');
const mock1 = createMockSpeechRuntime(sampleVoices);
const engine1 = createVoiceGuidanceEngine('shoulder-abduction-scapular', { runtime: mock1.runtime });
assert(engine1.enabled === false, 'Engine starts with enabled === false (OFF)');

// Feed frames while OFF -> nothing spoken
engine1.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.95 },
  now: 1000,
});
engine1.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.95 },
  now: 1200,
});
engine1.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  repData: { rep_completed: true, rep_count: 1 },
  analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.95 },
  now: 2000,
});
assert(mock1.spoken.length === 0, 'Remains completely silent while AI Voice Guidance is OFF');

// Toggle ON -> speaks confirmation; Toggle OFF -> cancels immediately
engine1.setEnabled(true, { now: 3000 });
assert(mock1.spoken.length === 1 && mock1.spoken[0].lang === 'en-US', 'Speaks English confirmation when toggled ON');
assert(mock1.spoken[0].voice?.lang === 'en-US', 'Uses selected English voice');
const cancelsBeforeOff = mock1.getCancelCount();
engine1.setEnabled(false);
assert(engine1.enabled === false, 'Switching OFF updates enabled state to false');
assert(mock1.getCancelCount() > cancelsBeforeOff, 'Switching OFF immediately calls speechSynthesis.cancel()');
assert(engine1.isSpeakingFlag === false, 'Switching OFF clears active speaking state');
engine1.dispose();

// 4. Exercise-specific cues (2 active exercises only)
console.log('4. Testing active-exercise-only cues (Shoulder Abduction & Shoulder External Rotation)...');
const abdCues = getVoiceCuesForExercise('shoulder-abduction-scapular');
const rotCues = getVoiceCuesForExercise('shoulder-external-rotation');
assert(Boolean(abdCues) && abdCues.moving === 'Slowly raise your arm diagonally.', 'Shoulder Abduction moving cue loaded from config');
assert(abdCues.returning === 'Slowly lower your arm.', 'Shoulder Abduction returning cue loaded');
assert(Boolean(rotCues) && rotCues.moving === 'Rotate your forearm outward slowly.', 'Shoulder External Rotation moving cue loaded');
assert(rotCues.returning === 'Slowly return to the starting position.', 'Shoulder External Rotation returning cue loaded');
assert(getVoiceCuesForExercise('seated-knee-extension') === null, 'Inactive knee exercise does not expose voice cues');
assert(getVoiceCuesForExercise('unknown-exercise') === null, 'Unsupported exercise returns null voice cues');

// 5. Smart speech lifecycle: Shoulder Abduction phase transitions, anti-spam, confidence gating, posture, rep & set completion
console.log('5. Testing smart speech cooldowns, confidence gating, posture & rep/set completion...');
assert(
  VOICE_PRIORITY.SET_COMPLETED < VOICE_PRIORITY.REP_COMPLETED &&
    VOICE_PRIORITY.REP_COMPLETED < VOICE_PRIORITY.POSTURE &&
    VOICE_PRIORITY.POSTURE < VOICE_PRIORITY.PHASE,
  'Priority order puts set/rep completion above posture and phase cues'
);
const mock2 = createMockSpeechRuntime(sampleVoices);
const abdEngine = new VoiceGuidanceEngine('shoulder-abduction-scapular', {
  runtime: mock2.runtime,
  globalCooldownMs: 2500,
  phaseCooldownMs: 6000,
  postureCooldownMs: 6000,
  postureConfirmFrames: 3,
  phaseConfirmFrames: 2,
});
abdEngine.setEnabled(true, { announceOnEnable: false, now: 1000 });

// Low-confidence & unstable frames suppressed before speaking posture/movement
assert(
  abdEngine.processFrame({
    cameraStatus: 'active',
    isTracking: true,
    analysis: {
      valid: false,
      state: MOVEMENT_STATES.LOW_CONFIDENCE,
      confidence: 0.3,
      postureAlert: 'Keep shoulders level',
    },
    now: 4000,
  }) === null,
  'Suppresses speech on low-confidence analysis frame'
);
assert(
  abdEngine.processFrame({
    cameraStatus: 'active',
    isTracking: true,
    analysis: {
      valid: true,
      cameraUnstable: true,
      state: MOVEMENT_STATES.MOVING,
      confidence: 0.9,
    },
    now: 4100,
  }) === null,
  'Suppresses speech when cameraUnstable is true'
);

// Establish START cleanly (2 confirm frames)
abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.92 }, now: 5000 });
abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.92 }, now: 5050 });
mock2.runtime.speechSynthesis.finishLast();

// Move to MOVING (requires 2 frames, then stays silent over next 20 frames)
abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.92 }, now: 5100 });
const moveSpoken = abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.92 }, now: 5150 });
assert(moveSpoken === 'Slowly raise your arm diagonally.', 'Speaks abduction upward cue on confirmed START -> MOVING transition');
mock2.runtime.speechSynthesis.finishLast();

let extraFrameSpeeches = 0;
for (let i = 0; i < 20; i++) {
  if (
    abdEngine.processFrame({
      cameraStatus: 'active',
      isTracking: true,
      analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.92 },
      now: 5200 + i * 33,
    })
  ) {
    extraFrameSpeeches += 1;
  }
}
assert(extraFrameSpeeches === 0, 'Does not speak repeatedly across 20 consecutive MOVING frames');

// Single-frame posture flicker ignored; 3 sustained frames speak upright cue
abdEngine.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.92, postureAlert: 'Shrug detected' },
  now: 8500,
});
assert(mock2.spoken.length === 1, 'Single-frame posture alert jitter does not trigger speech');
abdEngine.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.92, postureAlert: 'Shrug detected' },
  now: 8550,
});
const postureSpoken = abdEngine.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.92, postureAlert: 'Shrug detected' },
  now: 8600,
});
assert(postureSpoken === 'Keep your body upright.', 'Sustained posture alert triggers exercise-specific posture cue');
mock2.runtime.speechSynthesis.finishLast();

// Target reached then returning cue
abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.TARGET, confidence: 0.94 }, now: 12000 });
abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.TARGET, confidence: 0.94 }, now: 12050 });
abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.RETURNING, confidence: 0.94 }, now: 12100 });
const returnSpoken = abdEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.RETURNING, confidence: 0.94 }, now: 12150 });
assert(returnSpoken === 'Slowly lower your arm.', 'Returning transition after reaching target speaks lowering cue');
mock2.runtime.speechSynthesis.finishLast();

// Rep completion spoken once per rep (rep 1 of 3)
const repSpoken = abdEngine.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.95 },
  repData: { rep_completed: true, rep_count: 1 },
  currentSet: 1,
  targetReps: 3,
  now: 12500,
});
assert(repSpoken === 'Good repetition.', 'Rep completion speaks "Good repetition."');
assert(
  abdEngine.processFrame({
    cameraStatus: 'active',
    isTracking: true,
    analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.95 },
    repData: { rep_completed: true, rep_count: 1 },
    currentSet: 1,
    targetReps: 3,
    now: 12533,
  }) === null,
  'Duplicate frame for same completed rep does not repeat speech'
);
mock2.runtime.speechSynthesis.finishLast();

// Final rep of set triggers "Set completed. Take a short rest." directly
const setSpoken = abdEngine.processFrame({
  cameraStatus: 'active',
  isTracking: true,
  analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.95 },
  repData: { rep_completed: true, rep_count: 3 },
  currentSet: 1,
  targetReps: 3,
  now: 16000,
});
assert(setSpoken === 'Set completed. Take a short rest.', 'Reaching targetReps speaks set completion rest cue');
abdEngine.dispose();

// 6. Shoulder External Rotation cues test
console.log('6. Testing Shoulder External Rotation voice sequence...');
const mock3 = createMockSpeechRuntime(sampleVoices);
const rotEngine = createVoiceGuidanceEngine('shoulder-external-rotation', {
  runtime: mock3.runtime,
  postureConfirmFrames: 3,
  phaseConfirmFrames: 2,
});
rotEngine.setEnabled(true, { announceOnEnable: false, now: 1000 });
rotEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.9 }, now: 2000 });
rotEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.START, confidence: 0.9 }, now: 2050 });
rotEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.9 }, now: 2100 });
const rotMove = rotEngine.processFrame({ cameraStatus: 'active', isTracking: true, analysis: { valid: true, state: MOVEMENT_STATES.MOVING, confidence: 0.9 }, now: 2150 });
assert(rotMove === 'Rotate your forearm outward slowly.', 'Shoulder External Rotation speaks outward rotation cue');
rotEngine.dispose();

// 7. Verify ExerciseSessionPage UI switch wiring
console.log('7. Testing ExerciseSessionPage AI Voice Guidance switch & wiring...');
const sessionPageSource = fs.readFileSync(
  path.join(__dirname, '../pages/ExerciseSessionPage.jsx'),
  'utf8'
);
assert(sessionPageSource.includes('AI Voice Guidance'), 'ExerciseSessionPage labels switch "AI Voice Guidance"');
assert(
  sessionPageSource.includes('useState(false)'),
  'ExerciseSessionPage initializes AI Voice Guidance to OFF by default'
);
assert(
  sessionPageSource.includes('role="switch"') && sessionPageSource.includes('aria-checked={voiceEnabled}'),
  'AI Voice Guidance control uses accessible switch ARIA semantics'
);
assert(
  sessionPageSource.includes("voiceEnabled ? 'ON' : 'OFF'"),
  'ExerciseSessionPage clearly displays ON or OFF status'
);
assert(
  !sessionPageSource.includes('getUserMedia({ audio') &&
    !fs.readFileSync(path.join(__dirname, '../services/voiceGuidanceService.js'), 'utf8').includes('getUserMedia'),
  'Voice guidance never requests microphone access'
);

console.log(`\n============================================================`);
console.log(`Phase 12 Voice Guidance Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}

/**
 * Phase 10 — AI Accuracy & Exercise Validation Test Suite
 * Tests synthetic MediaPipe landmark sequences across the full AI pipeline:
 * LandmarkProcessor -> JointAngleEngine -> ExerciseAnalyzer -> RepCounter ->
 * MovementQualityAnalyzer -> RealTimeFeedbackEngine -> SessionController.
 */

import assert from 'assert';
import { LandmarkProcessor } from '../services/landmarkProcessor.js';
import { JointAngleEngine } from '../services/jointAngleService.js';
import { ExerciseAnalyzer } from '../services/exerciseAnalyzer.js';
import { RepCounter } from '../services/repCounter.js';
import { MovementQualityAnalyzer } from '../services/movementQualityAnalyzer.js';
import { RealTimeFeedbackEngine, FEEDBACK_TYPES } from '../services/feedbackEngine.js';
import {
  SEEDED_EXERCISE_SLUGS,
  ACTIVE_EXERCISE_SLUGS,
  INACTIVE_EXERCISE_SLUGS,
  getExerciseDefinition,
  isExerciseActive,
  MOVEMENT_STATES,
} from '../services/exerciseDefinitions.js';
import { SessionController, SESSION_STATES } from '../services/sessionController.js';

const DEG = Math.PI / 180;

function createBaseLandmarks(visibility = 0.96) {
  const pts = new Array(33).fill(null).map(() => ({ x: 0.5, y: 0.5, z: 0, visibility: 0.05 }));
  const setPt = (idx, x, y, vis = visibility) => {
    pts[idx] = { x, y, z: 0, visibility: vis };
  };

  // Neutral standing frame (torso height ~0.24, hip width ~0.10, shoulder width ~0.16)
  setPt(0, 0.5, 0.18); // nose
  setPt(11, 0.58, 0.28); // left shoulder
  setPt(12, 0.42, 0.28); // right shoulder
  setPt(13, 0.62, 0.40); // left elbow
  setPt(14, 0.38, 0.40); // right elbow
  setPt(15, 0.62, 0.52); // left wrist
  setPt(16, 0.38, 0.52); // right wrist
  setPt(23, 0.55, 0.52); // left hip
  setPt(24, 0.45, 0.52); // right hip
  setPt(25, 0.55, 0.72); // left knee
  setPt(26, 0.45, 0.72); // right knee
  setPt(27, 0.55, 0.90); // left ankle
  setPt(28, 0.45, 0.90); // right ankle
  return pts;
}

/**
 * Generates an anatomical 33-landmark pose calibrated to hit exact joint angles
 * for each of the 6 seeded rehabilitation exercises.
 */
function buildSyntheticExercisePose(slug, targetAngleDeg, options = {}) {
  const {
    side = 'right',
    visibility = 0.96,
    forwardLean = false,
    bentKnee = false,
    asymmetric = false,
    shoulderTilt = false,
    shiftX = 0,
    shiftY = 0,
    scale = 1,
  } = options;

  const pts = createBaseLandmarks(visibility);
  const rad = targetAngleDeg * DEG;

  if (slug === 'seated-knee-extension') {
    // Seated posture: trunk upright (hipAngle ~95°), thigh forward, shin angle from knee
    const hipX = 0.38;
    const hipY = 0.55;
    const kneeX = 0.56;
    const kneeY = 0.55;
    const shinLen = 0.20;
    // Relative to hip->knee (-1, 0): angle θ means vector (cos(180-θ), sin(180-θ))
    const vecAngle = Math.PI - rad;
    const ankleX = kneeX + shinLen * Math.cos(vecAngle);
    const ankleY = kneeY + shinLen * Math.sin(vecAngle);

    pts[11] = { x: 0.38, y: 0.30, z: 0, visibility };
    pts[12] = { x: 0.36, y: 0.30, z: 0, visibility };
    pts[23] = { x: hipX, y: hipY, z: 0, visibility };
    pts[24] = { x: hipX - 0.02, y: hipY, z: 0, visibility };
    if (side === 'left') {
      pts[25] = { x: kneeX, y: kneeY, z: 0, visibility };
      pts[27] = { x: ankleX, y: ankleY, z: 0, visibility };
      pts[26] = { x: kneeX - 0.02, y: kneeY, z: 0, visibility: 0.2 };
      pts[28] = { x: kneeX - 0.02, y: kneeY + 0.2, z: 0, visibility: 0.2 };
    } else {
      pts[26] = { x: kneeX, y: kneeY, z: 0, visibility };
      pts[28] = { x: ankleX, y: ankleY, z: 0, visibility };
      pts[25] = { x: kneeX + 0.02, y: kneeY, z: 0, visibility: 0.2 };
      pts[27] = { x: kneeX + 0.02, y: kneeY + 0.2, z: 0, visibility: 0.2 };
    }
  } else if (slug === 'supine-straight-leg-raise') {
    // Supine along horizontal X axis: shoulder left, hip middle, knee/ankle right
    // Trunk vector hip->shoulder = (-1, 0). Thigh raised up at (180 - targetAngleDeg) from floor
    const hipX = 0.44;
    const hipY = 0.72;
    const raiseFromFloorRad = Math.PI - rad;
    const thighLen = 0.20;
    const shinLen = 0.18;
    const kneeX = hipX + thighLen * Math.cos(raiseFromFloorRad);
    const kneeY = hipY - thighLen * Math.sin(raiseFromFloorRad);
    const shinAngle = bentKnee ? raiseFromFloorRad - 65 * DEG : raiseFromFloorRad;
    const ankleX = kneeX + shinLen * Math.cos(shinAngle);
    const ankleY = kneeY - shinLen * Math.sin(shinAngle);

    pts[11] = { x: 0.20, y: 0.70, z: 0, visibility };
    pts[12] = { x: 0.20, y: 0.72, z: 0, visibility };
    pts[23] = { x: hipX, y: hipY - 0.02, z: 0, visibility };
    pts[24] = { x: hipX, y: hipY, z: 0, visibility };
    if (side === 'left') {
      pts[25] = { x: kneeX, y: kneeY, z: 0, visibility };
      pts[27] = { x: ankleX, y: ankleY, z: 0, visibility };
      pts[26] = { x: hipX + thighLen, y: hipY, z: 0, visibility: 0.2 };
      pts[28] = { x: hipX + thighLen + shinLen, y: hipY, z: 0, visibility: 0.2 };
    } else {
      pts[26] = { x: kneeX, y: kneeY, z: 0, visibility };
      pts[28] = { x: ankleX, y: ankleY, z: 0, visibility };
      pts[25] = { x: hipX + thighLen, y: hipY - 0.02, z: 0, visibility: 0.2 };
      pts[27] = { x: hipX + thighLen + shinLen, y: hipY - 0.02, z: 0, visibility: 0.2 };
    }
  } else if (slug === 'wall-slide-squat') {
    // Both knees bent in sagittal/semi-frontal view so hip->knee->ankle equals targetAngleDeg
    const halfBend = (Math.PI - rad) / 2;
    const thighLen = 0.18;
    const shinLen = 0.18;

    const placeLeg = (hipIdx, kneeIdx, ankleIdx, xOffset, angleRadOverride = null) => {
      const a = angleRadOverride !== null ? (Math.PI - angleRadOverride * DEG) / 2 : halfBend;
      const hipY = 0.52;
      const kneeX = xOffset + thighLen * Math.sin(a);
      const kneeY = hipY + thighLen * Math.cos(a);
      const ankleX = xOffset;
      const ankleY = kneeY + shinLen * Math.cos(a);
      pts[hipIdx] = { x: xOffset, y: hipY, z: 0, visibility };
      pts[kneeIdx] = { x: kneeX, y: kneeY, z: 0, visibility };
      pts[ankleIdx] = { x: ankleX, y: ankleY, z: 0, visibility };
    };

    placeLeg(24, 26, 28, 0.45);
    placeLeg(23, 25, 27, 0.55, asymmetric ? Math.min(175, targetAngleDeg + 28) : null);

    // Upright trunk keeps hip angle > 105° when sliding along wall; forwardLean collapses hip angle (< 65°)
    pts[12] = forwardLean
      ? { x: 0.64, y: 0.55, z: 0, visibility }
      : { x: 0.44, y: 0.26, z: 0, visibility };
    pts[11] = forwardLean
      ? { x: 0.68, y: 0.55, z: 0, visibility }
      : { x: 0.56, y: 0.26, z: 0, visibility };
  } else if (slug === 'shoulder-abduction-scapular') {
    // Frontal plane shoulder abduction: hip->shoulder is vertical upward (0, -1), down trunk is (0, +1)
    const shY = 0.28;
    const rShX = 0.42;
    const lShX = 0.58;
    const armLen = 0.18;

    pts[12] = { x: rShX, y: shoulderTilt ? shY - 0.05 : shY, z: 0, visibility };
    pts[11] = { x: lShX, y: shoulderTilt ? shY + 0.04 : shY, z: 0, visibility };
    pts[24] = { x: 0.45, y: 0.56, z: 0, visibility };
    pts[23] = { x: 0.55, y: 0.56, z: 0, visibility };

    const placeArm = (shPt, elbowIdx, wristIdx, dirX, angleDeg) => {
      const a = angleDeg * DEG;
      const ex = shPt.x + dirX * armLen * Math.sin(a);
      const ey = shPt.y + armLen * Math.cos(a);
      pts[elbowIdx] = { x: ex, y: ey, z: 0, visibility };
      pts[wristIdx] = {
        x: ex + dirX * armLen * 0.85 * Math.sin(a),
        y: ey + armLen * 0.85 * Math.cos(a),
        z: 0,
        visibility,
      };
    };

    if (side === 'left') {
      placeArm(pts[11], 13, 15, +1, targetAngleDeg);
      placeArm(pts[12], 14, 16, -1, 18); // keep right arm at rest
    } else {
      placeArm(pts[12], 14, 16, -1, targetAngleDeg);
      placeArm(pts[11], 13, 15, +1, 18); // keep left arm at rest
    }
  } else if (slug === 'shoulder-external-rotation') {
    // Upper arm tucked along side (shoulder -> elbow vertically down)
    // Forearm rotates outward so elbow angle (shoulder -> elbow -> wrist) matches targetAngleDeg
    const sh = side === 'left' ? { x: 0.58, y: 0.28 } : { x: 0.42, y: 0.28 };
    const elb = { x: sh.x, y: 0.44 };
    const forearmLen = 0.16;
    // Vector elbow->shoulder is (0, -1). Vector elbow->wrist at angle θ from (0, -1):
    const dirX = side === 'left' ? +1 : -1;
    const wristX = elb.x + dirX * forearmLen * Math.sin(rad);
    const wristY = elb.y - forearmLen * Math.cos(rad);

    if (side === 'left') {
      pts[11] = { ...sh, z: 0, visibility };
      pts[13] = { ...elb, z: 0, visibility };
      pts[15] = { x: wristX, y: wristY, z: 0, visibility };
    } else {
      pts[12] = { ...sh, z: 0, visibility };
      pts[14] = { ...elb, z: 0, visibility };
      pts[16] = { x: wristX, y: wristY, z: 0, visibility };
    }
  } else if (slug === 'glute-bridge-pelvic-tilt') {
    // Supine knees bent: shoulder -> hip -> knee reaches targetAngleDeg
    const hipX = 0.48;
    const hipY = 0.62;
    const thighLen = 0.19;
    const shX = 0.24;
    const shY = 0.72;
    // Trunk vector hip->shoulder
    const dxS = shX - hipX;
    const dyS = shY - hipY;
    const sAngle = Math.atan2(dyS, dxS);
    // Rotate trunk vector by targetAngleDeg (clockwise upward/rightward into bridge)
    const kAngle = sAngle - rad;
    const kneeX = hipX + thighLen * Math.cos(kAngle);
    const kneeY = hipY + thighLen * Math.sin(kAngle);

    pts[12] = { x: shX, y: shY, z: 0, visibility };
    pts[11] = { x: shX, y: shY - 0.02, z: 0, visibility };
    pts[24] = { x: hipX, y: hipY, z: 0, visibility };
    pts[26] = { x: kneeX, y: kneeY, z: 0, visibility };
    pts[28] = { x: kneeX + 0.04, y: 0.78, z: 0, visibility };

    if (asymmetric) {
      // Drop left hip markedly so left_hip angle stays low (~120°) while right_hip hits target
      pts[23] = { x: hipX, y: hipY + 0.09, z: 0, visibility };
      pts[25] = { x: kneeX, y: kneeY - 0.02, z: 0, visibility };
      pts[27] = { x: kneeX + 0.04, y: 0.78, z: 0, visibility };
    } else {
      pts[23] = { x: hipX, y: hipY - 0.02, z: 0, visibility };
      pts[25] = { x: kneeX, y: kneeY - 0.02, z: 0, visibility };
      pts[27] = { x: kneeX + 0.04, y: 0.76, z: 0, visibility };
    }
  }

  // Apply uniform camera shift / scale around center (0.5, 0.5) if testing camera jitter
  if (shiftX !== 0 || shiftY !== 0 || scale !== 1) {
    return pts.map((p) => ({
      ...p,
      x: 0.5 + (p.x - 0.5) * scale + shiftX,
      y: 0.5 + (p.y - 0.5) * scale + shiftY,
    }));
  }

  return pts;
}

function interpolateSequence(startDeg, peakDeg, stepsPerPhase = 6) {
  const angles = [];
  for (let i = 0; i < stepsPerPhase; i++) {
    angles.push(startDeg);
  }
  for (let i = 1; i <= stepsPerPhase; i++) {
    angles.push(startDeg + ((peakDeg - startDeg) * i) / stepsPerPhase);
  }
  for (let i = 0; i < 3; i++) {
    angles.push(peakDeg);
  }
  for (let i = 1; i <= stepsPerPhase; i++) {
    angles.push(peakDeg - ((peakDeg - startDeg) * i) / stepsPerPhase);
  }
  for (let i = 0; i < 3; i++) {
    angles.push(startDeg);
  }
  return angles;
}

function runPipelineFrames(slug, angleSequence, options = {}) {
  const { preferredSide = 'right', alpha = 0.85, poseOptions = {} } = options;
  const processor = new LandmarkProcessor({ smoothingAlpha: alpha, minConfidence: 0.5 });
  const angleEngine = new JointAngleEngine({ minConfidence: 0.5 });
  const analyzer = new ExerciseAnalyzer(slug, { preferredSide });
  const repCounter = new RepCounter(slug);
  const qualityAnalyzer = new MovementQualityAnalyzer(slug);
  const feedbackEngine = new RealTimeFeedbackEngine();

  let timestampMs = 1000;
  let lastResult = null;
  const alertsSeen = [];
  const feedbackSeen = [];
  const statesSeen = [];

  for (const angleDeg of angleSequence) {
    timestampMs += 250; // ~4 fps synthetic steps -> ~3.5s rep duration
    const raw = buildSyntheticExercisePose(slug, angleDeg, {
      side: preferredSide === 'left' ? 'left' : 'right',
      ...poseOptions,
    });
    const proc = processor.process(raw);
    const joints = angleEngine.calculateAll(proc);
    const analysis = analyzer.analyze(proc, joints, timestampMs);
    const repData = repCounter.process(analysis, timestampMs);
    qualityAnalyzer.recordFrame(analysis, joints, proc, timestampMs);
    const qualityData = repData?.rep_completed
      ? qualityAnalyzer.evaluateRepetition(repData)
      : null;
    const feedbackData = feedbackEngine.evaluate({
      cameraStatus: 'active',
      pose: proc,
      analysis,
      repData,
      qualityData,
      timestamp: timestampMs,
    });

    statesSeen.push(analysis.state);
    if (analysis.postureAlert) alertsSeen.push(analysis.postureAlert);
    if (feedbackData?.message) feedbackSeen.push(feedbackData);

    lastResult = {
      proc,
      joints,
      analysis,
      repData,
      qualityData,
      feedbackData,
    };
  }

  return {
    repCount: lastResult?.repData?.rep_count ?? lastResult?.repData?.repCount ?? 0,
    lastResult,
    alertsSeen,
    feedbackSeen,
    statesSeen,
    sessionQuality: qualityAnalyzer.getSessionQuality(),
  };
}

async function runTests() {
  console.log('\n--- Running Phase 10 AI Accuracy & Exercise Validation Tests ---\n');

  // 1. Validate active shoulder catalog (2 exercises) + preserved definitions (4 temporarily inactive)
  console.log('1. Validating active shoulder catalog (2) and preserved synthetic definitions (6 total)...');
  assert.deepStrictEqual(
    ACTIVE_EXERCISE_SLUGS,
    ['shoulder-abduction-scapular', 'shoulder-external-rotation'],
    'Only the two shoulder exercises should be active'
  );
  assert.deepStrictEqual(
    INACTIVE_EXERCISE_SLUGS,
    ['seated-knee-extension', 'supine-straight-leg-raise', 'wall-slide-squat', 'glute-bridge-pelvic-tilt'],
    'The four deactivated exercises should be listed in INACTIVE_EXERCISE_SLUGS'
  );
  for (const activeSlug of ACTIVE_EXERCISE_SLUGS) {
    assert.strictEqual(isExerciseActive(activeSlug), true, `${activeSlug} must be active`);
  }
  for (const inactiveSlug of INACTIVE_EXERCISE_SLUGS) {
    assert.strictEqual(isExerciseActive(inactiveSlug), false, `${inactiveSlug} must be inactive`);
  }

  const exerciseRanges = {
    'seated-knee-extension': { start: 92, peak: 174 },
    'supine-straight-leg-raise': { start: 170, peak: 124 },
    'wall-slide-squat': { start: 170, peak: 122 },
    'shoulder-abduction-scapular': { start: 22, peak: 98 },
    'shoulder-external-rotation': { start: 90, peak: 132 },
    'glute-bridge-pelvic-tilt': { start: 128, peak: 172 },
  };

  for (const slug of SEEDED_EXERCISE_SLUGS) {
    const def = getExerciseDefinition(slug);
    assert(def, `Missing definition for seeded slug: ${slug}`);
    const range = exerciseRanges[slug];
    const twoReps = [
      ...interpolateSequence(range.start, range.peak, 5),
      ...interpolateSequence(range.start, range.peak, 5),
    ];
    const run = runPipelineFrames(slug, twoReps, {
      preferredSide: def.defaultSide === 'both' ? 'both' : 'right',
    });

    assert.strictEqual(
      run.repCount,
      2,
      `${slug}: expected 2 counted reps from synthetic pose sequence, got ${run.repCount} (states: ${run.statesSeen.join(',')})`
    );
    assert(
      run.sessionQuality && typeof run.sessionQuality.score === 'number' && run.sessionQuality.score > 0,
      `${slug}: expected positive measured session quality score`
    );
    const statusLabel = isExerciseActive(slug) ? 'ACTIVE' : 'INACTIVE (preserved)';
    console.log(`  [PASS] ${slug} [${statusLabel}]: 2/2 reps counted, mean score=${run.sessionQuality.score}`);
  }

  // 2. Incomplete repetitions produce zero false counts & mid-rep dip recovery prevents missed reps
  console.log('2. Testing false-rep rejection and mid-rep reversal recovery...');
  const incompleteSeq = [92, 95, 115, 130, 120, 100, 92, 92]; // stops well short of seated-knee-extension target (>=155)
  const incompleteRun = runPipelineFrames('seated-knee-extension', incompleteSeq, { preferredSide: 'right' });
  assert.strictEqual(incompleteRun.repCount, 0, 'Incomplete rep must NOT count as a repetition');
  console.log('  [PASS] Incomplete movement produced 0 false repetitions.');

  // Direct ExerciseAnalyzer + RepCounter test for mid-rep dip (TARGET -> RETURNING -> TARGET -> IDLE)
  const recoveryAnalyzer = new ExerciseAnalyzer('shoulder-abduction-scapular', { preferredSide: 'right' });
  const recoveryCounter = new RepCounter('shoulder-abduction-scapular');
  const recoveryPose = {
    landmarks: [],
    byName: {
      rightShoulder: { x: 0.42, y: 0.28, visibility: 0.95, isValid: true },
      rightElbow: { x: 0.28, y: 0.28, visibility: 0.95, isValid: true },
      rightHip: { x: 0.45, y: 0.56, visibility: 0.95, isValid: true },
    },
    avgConfidence: 0.95,
  };
  const stepAngles = [22, 24, 55, 92, 75, 94, 72, 40, 22, 22];
  let ts = 1000;
  let recoveryReps = 0;
  for (const a of stepAngles) {
    ts += 250;
    const analysis = recoveryAnalyzer.analyze(
      recoveryPose,
      { rightShoulder: { joint: 'rightShoulder', angle: a, isValid: true, confidence: 0.95 } },
      ts
    );
    recoveryReps = recoveryCounter.process(analysis, ts).rep_count;
  }
  assert.strictEqual(recoveryReps, 1, 'Mid-rep wobble back into target zone must complete cleanly as 1 rep (no missed rep)');
  console.log('  [PASS] Mid-rep dip recovery counted cleanly as 1 rep.');

  // 3. Incorrect posture detection & clear real-time warnings
  console.log('3. Testing incorrect posture classification across exercises...');
  const leanRun = runPipelineFrames(
    'wall-slide-squat',
    interpolateSequence(170, 122, 5),
    { preferredSide: 'both', poseOptions: { forwardLean: true } }
  );
  assert(
    leanRun.alertsSeen.some((m) => m.toLowerCase().includes('back') || m.toLowerCase().includes('upright')),
    'Wall-slide squat with forward lean should trigger upright back/torso posture feedback'
  );
  console.log(`  [PASS] Wall-slide squat forward lean warning: "${leanRun.alertsSeen[0]}"`);

  const bentLegRun = runPipelineFrames(
    'supine-straight-leg-raise',
    interpolateSequence(170, 124, 5),
    { preferredSide: 'right', poseOptions: { bentKnee: true } }
  );
  assert(
    bentLegRun.alertsSeen.some((m) => m.toLowerCase().includes('knee') && m.toLowerCase().includes('straight')),
    'Supine straight-leg raise with bent knee should warn to keep knee straight'
  );
  console.log(`  [PASS] Supine SLR bent-knee warning: "${bentLegRun.alertsSeen[0]}"`);

  const shrugRun = runPipelineFrames(
    'shoulder-abduction-scapular',
    interpolateSequence(22, 96, 5),
    { preferredSide: 'right', poseOptions: { shoulderTilt: true } }
  );
  assert(
    shrugRun.alertsSeen.some((m) => m.toLowerCase().includes('shrug') || m.toLowerCase().includes('level')),
    'Shoulder abduction with shoulder elevation/tilt should emit shoulder-level warning'
  );
  console.log(`  [PASS] Shoulder abduction elevation warning: "${shrugRun.alertsSeen[0]}"`);

  const asymBridgeRun = runPipelineFrames(
    'glute-bridge-pelvic-tilt',
    interpolateSequence(128, 170, 5),
    { preferredSide: 'both', poseOptions: { asymmetric: true } }
  );
  assert(
    asymBridgeRun.alertsSeen.some((m) => m.toLowerCase().includes('pelvis') || m.toLowerCase().includes('hips level')),
    'Glute bridge with hip drop/asymmetry should warn about keeping hips level'
  );
  console.log(`  [PASS] Glute bridge pelvic asymmetry warning: "${asymBridgeRun.alertsSeen[0]}"`);

  // 4. Poor lighting, partial visibility, and sudden camera movement handling
  console.log('4. Testing poor lighting, partial visibility, and camera movement stability...');
  // Marginal visibility (e.g. dim room where landmarks report low confidence 0.35)
  const marginalLightPose = buildSyntheticExercisePose('seated-knee-extension', 140, {
    side: 'right',
    visibility: 0.35,
  });
  const procMarginal = new LandmarkProcessor({ minConfidence: 0.2 }).process(marginalLightPose);
  const marginalJoints = new JointAngleEngine({ minConfidence: 0.2 }).calculateAll(procMarginal);
  const lowAnalyzer = new ExerciseAnalyzer('seated-knee-extension', { preferredSide: 'right', minConfidence: 0.5 });
  const lowAnalysis = lowAnalyzer.analyze(procMarginal, marginalJoints, 1000);
  assert.strictEqual(lowAnalysis.state, MOVEMENT_STATES.LOW_CONFIDENCE, 'Low confidence landmarks must enter LOW_CONFIDENCE');
  assert(
    lowAnalysis.feedback.toLowerCase().includes('lighting') ||
      lowAnalysis.feedback.toLowerCase().includes('confidence') ||
      lowAnalysis.feedback.toLowerCase().includes('visible'),
    `Low confidence state should give helpful lighting/visibility feedback, got: ${lowAnalysis.feedback}`
  );
  const lowFb = new RealTimeFeedbackEngine().evaluate({
    cameraStatus: 'active',
    pose: procMarginal,
    analysis: lowAnalysis,
    timestamp: 5000,
  });
  assert.strictEqual(lowFb.feedback_type, FEEDBACK_TYPES.POSITION, 'LOW_CONFIDENCE must map to POSITION feedback');

  // Default threshold (0.5) on dim frame (0.25) -> landmarks present but blurry/dim -> LOW_CONFIDENCE
  const veryDimPose = buildSyntheticExercisePose('seated-knee-extension', 140, {
    side: 'right',
    visibility: 0.25,
  });
  const procDim = new LandmarkProcessor({ minConfidence: 0.5 }).process(veryDimPose);
  const dimJoints = new JointAngleEngine({ minConfidence: 0.5 }).calculateAll(procDim);
  const dimAnalysis = lowAnalyzer.analyze(procDim, dimJoints, 1100);
  assert.strictEqual(dimAnalysis.state, MOVEMENT_STATES.LOW_CONFIDENCE);
  assert(dimAnalysis.feedback.toLowerCase().includes('visible'));

  // Partial visibility: remove ankle from active landmarks -> INVALID with exercise-specific message
  const partialPose = buildSyntheticExercisePose('seated-knee-extension', 135, { side: 'right', visibility: 0.96 });
  const procPartial = new LandmarkProcessor({ minConfidence: 0.5 }).process(partialPose);
  delete procPartial.byName.rightAnkle;
  const partialJoints = new JointAngleEngine({ minConfidence: 0.5 }).calculateAll(procPartial);
  const partialAnalysis = lowAnalyzer.analyze(procPartial, partialJoints, 1250);
  assert.strictEqual(partialAnalysis.state, MOVEMENT_STATES.INVALID, 'Missing required working ankle landmark must trigger INVALID');
  assert(
    partialAnalysis.feedback.toLowerCase().includes('leg') &&
      partialAnalysis.feedback.toLowerCase().includes('side profile'),
    `Partial visibility feedback should reference leg & side profile setup, got: ${partialAnalysis.feedback}`
  );

  // Camera movement jump test
  const camProc = new LandmarkProcessor({ smoothingAlpha: 1.0, minConfidence: 0.5 });
  const camAngleEngine = new JointAngleEngine({ minConfidence: 0.5 });
  const camAnalyzer = new ExerciseAnalyzer('wall-slide-squat', { preferredSide: 'both' });
  const camRep = new RepCounter('wall-slide-squat');
  const camFb = new RealTimeFeedbackEngine();

  const stableFrame = camProc.process(buildSyntheticExercisePose('wall-slide-squat', 150));
  const stableJoints = camAngleEngine.calculateAll(stableFrame);
  camRep.process(camAnalyzer.analyze(stableFrame, stableJoints, 5000), 5000);

  const jumpedFrame = camProc.process(
    buildSyntheticExercisePose('wall-slide-squat', 120, { shiftX: 0.35, scale: 1.65 })
  );
  const jumpedJoints = camAngleEngine.calculateAll(jumpedFrame);
  const jumpAnalysis = camAnalyzer.analyze(jumpedFrame, jumpedJoints, 8000);
  const jumpRep = camRep.process(jumpAnalysis, 8000);
  const jumpFb = camFb.evaluate({
    cameraStatus: 'active',
    pose: jumpedFrame,
    analysis: jumpAnalysis,
    repData: jumpRep,
    timestamp: 8000,
  });

  assert.strictEqual(jumpAnalysis.cameraUnstable, true, 'Sudden camera jump must set cameraUnstable=true');
  assert.strictEqual(jumpRep.rep_count, 0, 'Camera jump must not trigger any rep count');
  assert.strictEqual(jumpFb.feedback_type, FEEDBACK_TYPES.POSITION, 'Camera jump must emit POSITION feedback');
  assert(jumpFb.message.toLowerCase().includes('camera'), 'Camera jump feedback must instruct user to keep camera steady');
  console.log('  [PASS] Low-light, partial-visibility, and sudden camera movement guards verified.');

  // 5. Strict Left / Right side selection
  console.log('5. Testing strict Left / Right side selection...');
  const leftOnlyAnalyzer = new ExerciseAnalyzer('shoulder-abduction-scapular', { preferredSide: 'left' });
  const leftOnlyCounter = new RepCounter('shoulder-abduction-scapular');
  const sidePoseVisible = {
    landmarks: [],
    byName: {
      leftShoulder: { x: 0.58, y: 0.28, visibility: 0.95, isValid: true },
      leftElbow: { x: 0.62, y: 0.40, visibility: 0.95, isValid: true },
      leftHip: { x: 0.55, y: 0.56, visibility: 0.95, isValid: true },
      rightShoulder: { x: 0.42, y: 0.28, visibility: 0.99, isValid: true },
      rightElbow: { x: 0.38, y: 0.40, visibility: 0.99, isValid: true },
      rightHip: { x: 0.45, y: 0.56, visibility: 0.99, isValid: true },
    },
    avgConfidence: 0.96,
  };
  const rightArmMovesJoints = [22, 45, 70, 95, 70, 45, 22].map((ang) => ({
    leftShoulder: { joint: 'leftShoulder', angle: 20, isValid: true, confidence: 0.95 },
    rightShoulder: { joint: 'rightShoulder', angle: ang, isValid: true, confidence: 0.99 },
  }));
  let sideTs = 2000;
  let lastLeftRepCount = 0;
  for (const j of rightArmMovesJoints) {
    sideTs += 250;
    const analysis = leftOnlyAnalyzer.analyze(sidePoseVisible, j, sideTs);
    assert.strictEqual(analysis.primaryJoint, 'leftShoulder', 'Strict left mode must stay locked to leftShoulder');
    lastLeftRepCount = leftOnlyCounter.process(analysis, sideTs).rep_count;
  }
  assert.strictEqual(lastLeftRepCount, 0, 'Moving right arm must NOT count reps when left side is prescribed');

  // Even when left side confidence drops low, do NOT switch to valid right limb
  const occludedLeftAnalysis = leftOnlyAnalyzer.analyze(
    {
      landmarks: [],
      byName: {
        ...sidePoseVisible.byName,
        leftShoulder: { x: 0.58, y: 0.28, visibility: 0.1, isValid: false },
      },
      avgConfidence: 0.8,
    },
    {
      leftShoulder: { joint: 'leftShoulder', angle: null, isValid: false, confidence: 0.1 },
      rightShoulder: { joint: 'rightShoulder', angle: 95, isValid: true, confidence: 0.98 },
    },
    sideTs + 250
  );
  assert.notStrictEqual(occludedLeftAnalysis.primaryJoint, 'rightShoulder', 'Strict left side must NEVER flip to rightShoulder when left is occluded');
  assert(
    occludedLeftAnalysis.state === MOVEMENT_STATES.LOW_CONFIDENCE ||
      occludedLeftAnalysis.state === MOVEMENT_STATES.INVALID,
    `Occluded left side must report INVALID or LOW_CONFIDENCE, got ${occludedLeftAnalysis.state}`
  );
  console.log('  [PASS] Strict side selection stays locked to prescribed limb without opposite-side fallback.');

  // 6. Deterministic quality scores & multi-set SessionController consistency
  console.log('6. Testing deterministic speed scoring and multi-set SessionController metrics...');
  const qA = new MovementQualityAnalyzer('seated-knee-extension');
  const qB = new MovementQualityAnalyzer('seated-knee-extension');
  const mockAnalysis = {
    state: MOVEMENT_STATES.IDLE,
    activeAngle: 170,
    isValid: true,
    postureAlert: null,
  };
  const mockRepEvent = { rep_completed: true, rep_count: 1, rep_duration_ms: 2800, is_valid_rep: true };
  qA.recordFrame(mockAnalysis, {}, {}, 2200);
  qA.recordFrame(mockAnalysis, {}, {}, 5000);
  const sA = qA.evaluateRepetition(mockRepEvent);
  qB.recordFrame(mockAnalysis, {}, {}, 2200);
  qB.recordFrame(mockAnalysis, {}, {}, 5000);
  const sB = qB.evaluateRepetition(mockRepEvent);
  assert.strictEqual(sA.score, sB.score, 'Deterministic speed scoring must yield identical scores for identical reps');
  assert.strictEqual(sA.speed_score, sB.speed_score);

  const submittedPayloads = [];
  const ctrl = new SessionController({
    exerciseId: 'ex-bridge-006',
    exerciseSlug: 'glute-bridge-pelvic-tilt',
    exerciseName: 'Glute Bridge & Pelvic Tilt',
    assignmentId: 'assign-p10',
    targetReps: 2,
    targetSets: 3,
  });
  ctrl.start(performance.now() - 18000);

  // Set 1 (2 reps, rep scores 90 & 80 -> mean 85)
  ctrl.updateTelemetry({ repCount: 1, totalRepCount: 1, activeAngle: 168, qualityData: { rep_number: 1, score: 90 } });
  ctrl.updateTelemetry({ repCount: 2, totalRepCount: 2, activeAngle: 171, qualityData: { rep_number: 2, score: 80 } });
  ctrl.advanceSet(2);

  // Set 2 (PoseCameraView resets per-set rep_number back to 1..2; scores 70 & 80)
  ctrl.updateTelemetry({ repCount: 1, totalRepCount: 3, activeAngle: 166, qualityData: { rep_number: 1, score: 70 } });
  ctrl.updateTelemetry({ repCount: 2, totalRepCount: 4, activeAngle: 174, qualityData: { rep_number: 2, score: 80 } });
  ctrl.advanceSet(4);

  // Set 3 (scores 95 & 95; total across all 6 reps = (90+80+70+80+95+95)/6 = 85.0)
  ctrl.updateTelemetry({ repCount: 1, totalRepCount: 5, activeAngle: 170, qualityData: { rep_number: 1, score: 95 } });
  ctrl.updateTelemetry({ repCount: 2, totalRepCount: 6, activeAngle: 172, qualityData: { rep_number: 2, score: 95 } });

  const results = await ctrl.complete({
    customLogger: async (payload) => {
      submittedPayloads.push(payload);
      return { status: 'saved', data: { id: 'sess-p10' } };
    },
  });
  assert.strictEqual(ctrl.status, SESSION_STATES.COMPLETED);
  assert.strictEqual(results.completed_sets, 3, 'All 3 sets completed');
  assert.strictEqual(results.completed_reps, 6, 'Cumulative reps across 3 sets preserved');
  assert.strictEqual(results.total_target_reps, 6, 'total_target_reps reflects sets * reps');
  assert.strictEqual(results.movement_score, 85, 'Multi-set mean movement score averages across all 3 sets');
  assert.strictEqual(results.peak_angle_degrees, 174, 'Peak angle tracks highest measured angle across all sets');
  assert.deepStrictEqual(results.metrics_availability, {
    repetitions: 'measured',
    duration: 'measured',
    peak_angle: 'measured',
    movement_score: 'measured',
  });

  // Verify backend SessionCreateRequest compatibility
  assert.strictEqual(submittedPayloads.length, 1);
  const p = submittedPayloads[0];
  assert.strictEqual(p.exercise_id, 'ex-bridge-006');
  assert.strictEqual(p.exercise_slug, 'glute-bridge-pelvic-tilt');
  assert.strictEqual(p.exercise_name, 'Glute Bridge & Pelvic Tilt');
  assert.strictEqual(p.assignment_id, 'assign-p10');
  assert.strictEqual(p.sets_completed, 3);
  assert.strictEqual(p.reps_completed, 6);
  assert.strictEqual(p.average_form_accuracy_pct, 85);
  assert.strictEqual(p.peak_angle_degrees, 174);
  assert(typeof p.duration_seconds === 'number' && p.duration_seconds > 0);
  assert(typeof p.client_session_id === 'string' && p.client_session_id.length > 0);

  // Zero-movement session must report unavailable metrics cleanly instead of fabricated defaults
  const emptyCtrl = new SessionController({
    exerciseId: 'ex-knee-001',
    exerciseSlug: 'seated-knee-extension',
    exerciseName: 'Seated Knee Extension',
    targetReps: 10,
    targetSets: 2,
  });
  emptyCtrl.start(performance.now() - 2000);
  const emptyResults = await emptyCtrl.complete({ customLogger: async () => ({ status: 'ignored' }) });
  assert.strictEqual(emptyResults.no_movement_detected, true);
  assert.strictEqual(emptyResults.movement_score, null);
  assert.strictEqual(emptyResults.peak_angle_degrees, null);
  assert.strictEqual(emptyResults.metrics_availability.movement_score, 'unavailable');
  assert.strictEqual(emptyResults.metrics_availability.peak_angle, 'unavailable');
  assert.strictEqual(emptyResults.metrics_availability.repetitions, 'none');

  console.log('  [PASS] Multi-set SessionController accumulation, unavailable metrics, & backend schema compatibility verified.');

  console.log('\n============================================================');
  console.log('Phase 10 AI Accuracy & Validation Suite: ALL PASSED!');
  console.log('============================================================\n');
}

runTests().catch((err) => {
  console.error('Phase 10 AI Accuracy Test Failed:', err);
  process.exit(1);
});

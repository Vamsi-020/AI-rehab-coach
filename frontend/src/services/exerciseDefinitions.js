/**
 * Exercise Definitions & Clinical Configuration Registry.
 *
 * Phase 10 & Phase 7: Reusable biomechanical specifications for therapeutic exercises.
 * Includes explicit definitions for all 6 seeded catalog exercises and legacy unit-test
 * exercise IDs. Unknown exercise IDs return null — never silently falling back to knee-flexion.
 */

export const MOVEMENT_STATES = {
  START: 'START',
  MOVING: 'MOVING',
  TARGET: 'TARGET',
  RETURNING: 'RETURNING',
  LOW_CONFIDENCE: 'LOW_CONFIDENCE',
  INVALID: 'INVALID',
};

export const EXERCISE_DEFINITIONS = {
  'seated-knee-extension': {
    id: 'seated-knee-extension',
    name: 'Seated Knee Extension',
    isActive: false,
    description:
      'Isolate quadriceps and restore full terminal extension from a seated bent-knee posture.',
    requiredLandmarks: ['leftHip', 'leftKnee', 'leftAnkle'],
    sideRequiredLandmarks: {
      left: ['leftHip', 'leftKnee', 'leftAnkle'],
      right: ['rightHip', 'rightKnee', 'rightAnkle'],
    },
    primaryJoints: ['leftKnee', 'rightKnee'],
    defaultSide: 'right',
    minConfidence: 0.5,
    // Seated rest is ~90° knee angle; extending straight increases angle toward 170°.
    movementDirection: 'increasing',
    startingPosition: {
      angle: 95,
      tolerance: 20, // 75° to 115°
    },
    targetPosition: {
      angle: 165,
      tolerance: 15, // 150° to 180°
    },
    returnPosition: {
      angle: 100,
      tolerance: 20, // 80° to 120°
    },
    postureRules: {
      minHipAngle: 55,
      excessiveLeanWarning: 'Sit upright with your back supported against the chair.',
    },
    techniqueTips: [
      'Sit tall with your back supported against the chair.',
      'Extend your lower leg smoothly until the knee approaches full straightness.',
      'Hold at peak extension for 2 seconds without locking the joint.',
      'Lower your foot back to the 90° starting position under control.',
    ],
    feedbackRules: {
      start: 'Sit with your knee bent near 90° to begin.',
      moving: 'Smoothly straighten your leg toward full extension.',
      target: 'Full extension reached. Hold briefly, then lower slowly.',
      returning: 'Lower your lower leg steadily back to the seated start.',
      incomplete: 'Foot lowered before reaching full knee extension.',
      lowConfidence: 'Ensure your hip, knee, and ankle are clearly visible.',
      invalid: 'Cannot detect leg landmarks. Position your side profile in view.',
    },
  },

  'supine-straight-leg-raise': {
    id: 'supine-straight-leg-raise',
    name: 'Supine Straight Leg Raise',
    isActive: false,
    description:
      'Lift a straight leg while lying supine to activate quadriceps and hip flexors without knee compression.',
    requiredLandmarks: ['leftShoulder', 'leftHip', 'leftKnee'],
    sideRequiredLandmarks: {
      left: ['leftShoulder', 'leftHip', 'leftKnee'],
      right: ['rightShoulder', 'rightHip', 'rightKnee'],
    },
    primaryJoints: ['leftHip', 'rightHip'],
    defaultSide: 'right',
    minConfidence: 0.5,
    // Supine straight leg on floor has ~170° Shoulder->Hip->Knee angle; lifting to 45° decreases hip angle toward 130°.
    movementDirection: 'decreasing',
    startingPosition: {
      angle: 170,
      tolerance: 12, // 158° to 180°
    },
    targetPosition: {
      angle: 130,
      tolerance: 15, // 115° to 145°
    },
    returnPosition: {
      angle: 165,
      tolerance: 15, // 150° to 180°
    },
    postureRules: {
      minWorkingKneeAngle: 145,
      kneeBendWarning: 'Keep your working knee straight while lifting your leg.',
    },
    techniqueTips: [
      'Lie flat on your back with the opposite knee bent and foot flat.',
      'Tighten your thigh muscle to keep the working knee completely straight.',
      'Lift the straight leg to about 45° elevation and hold for 2 seconds.',
      'Lower the leg slowly back to the mat without arching your lower back.',
    ],
    feedbackRules: {
      start: 'Lie flat with your straight leg resting on the mat.',
      moving: 'Keep knee locked straight and raise your leg smoothly to ~45°.',
      target: 'Target elevation reached. Hold steadily, then lower slowly.',
      returning: 'Lower your straight leg with control back to the mat.',
      incomplete: 'Leg lowered before reaching target elevation angle.',
      lowConfidence: 'Keep your torso, hip, and leg clearly visible to the camera.',
      invalid: 'Cannot detect hip and leg landmarks. Adjust camera framing.',
    },
  },

  'wall-slide-squat': {
    id: 'wall-slide-squat',
    name: 'Wall Slide Squat (45°)',
    isActive: false,
    description:
      'Build eccentric quadriceps strength while maintaining upright spinal alignment against a wall.',
    requiredLandmarks: [
      'leftHip',
      'rightHip',
      'leftKnee',
      'rightKnee',
      'leftAnkle',
      'rightAnkle',
    ],
    primaryJoints: ['leftKnee', 'rightKnee'],
    defaultSide: 'both',
    minConfidence: 0.5,
    // Standing ~170° decreasing to controlled ~125° knee angle (~45°-55° flexion).
    movementDirection: 'decreasing',
    startingPosition: {
      angle: 170,
      tolerance: 12, // 158° to 180°
    },
    targetPosition: {
      angle: 125,
      tolerance: 15, // 110° to 140°
    },
    returnPosition: {
      angle: 165,
      tolerance: 12, // 153° to 180°
    },
    postureRules: {
      minHipAngle: 75,
      excessiveLeanWarning: 'Keep your back flat against the wall without leaning forward.',
      maxBilateralKneeDiff: 20,
      asymmetryWarning: 'Keep weight evenly balanced across both knees.',
    },
    techniqueTips: [
      'Keep your shoulders and lower back resting flat against the wall.',
      'Slide down steadily toward a 45° knee bend — avoid dropping past 90°.',
      'Keep knees tracked directly over your toes.',
      'Press through your heels to slide back up to standing.',
    ],
    feedbackRules: {
      start: 'Stand tall with back supported against the wall.',
      moving: 'Slide down smoothly while keeping knees aligned over toes.',
      target: 'Target wall-slide depth reached. Hold briefly, then press up.',
      returning: 'Driving through your heels back to upright stance.',
      incomplete: 'Stood up before reaching target wall-slide depth.',
      lowConfidence: 'Ensure hips, knees, and ankles remain visible in frame.',
      invalid: 'Full lower-body landmarks not detected. Step back into frame.',
    },
  },

  'shoulder-abduction-scapular': {
    id: 'shoulder-abduction-scapular',
    name: 'Shoulder Abduction (Scapular Plane)',
    isActive: true,
    description:
      'Raise your arm laterally in the scapular plane (30 degrees forward of coronal) up to 90 degrees.',
    requiredLandmarks: ['leftShoulder', 'leftElbow'],
    sideRequiredLandmarks: {
      left: ['leftShoulder', 'leftElbow'],
      right: ['rightShoulder', 'rightElbow'],
    },
    primaryJoints: ['leftShoulder', 'rightShoulder'],
    defaultSide: 'left',
    minConfidence: 0.5,
    movementDirection: 'increasing',
    startingPosition: {
      angle: 25,
      tolerance: 15, // 10° to 40°
    },
    targetPosition: {
      angle: 90,
      tolerance: 15, // 75° to 105°
    },
    returnPosition: {
      angle: 30,
      tolerance: 15, // 15° to 45°
    },
    postureRules: {
      maxShoulderTiltRatio: 0.14,
      shoulderTiltWarning: 'Keep your shoulders level and avoid shrugging or leaning your torso.',
    },
    techniqueTips: [
      'Stand or sit upright with arms resting gently at your sides.',
      'Lift arm slightly forward (30° scapular plane) with thumb pointing upward.',
      'Stop at shoulder height (~90°) and avoid shrugging your shoulder.',
      'Lower arm smoothly back to your side.',
    ],
    feedbackRules: {
      start: 'Rest your arm at your side to begin.',
      moving: 'Raise arm smoothly in the scapular plane toward 90 degrees.',
      target: 'Target elevation reached. Controlled pause before lowering.',
      returning: 'Smoothly lower your arm back to your side.',
      incomplete: 'Arm lowered before reaching target abduction height.',
      lowConfidence: 'Ensure your shoulder and arm are in clear view.',
      invalid: 'Cannot detect shoulder landmarks. Adjust camera view.',
    },
    voiceCues: {
      enabled: 'Voice guidance on. Stand or sit upright with your arm at your side.',
      moving: 'Slowly raise your arm diagonally.',
      target: 'Hold briefly at shoulder height.',
      returning: 'Slowly lower your arm.',
      posture: ['Keep your body upright.', 'Keep your shoulder relaxed.'],
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      lowConfidence: 'Please keep your shoulder and arm clearly visible.',
    },
  },

  'shoulder-external-rotation': {
    id: 'shoulder-external-rotation',
    name: 'Shoulder External Rotation',
    isActive: true,
    description:
      'Rotate forearm outward with elbow bent 90° and tucked at your side to strengthen rotator cuff stabilizers.',
    requiredLandmarks: ['leftShoulder', 'leftElbow', 'leftWrist'],
    sideRequiredLandmarks: {
      left: ['leftShoulder', 'leftElbow', 'leftWrist'],
      right: ['rightShoulder', 'rightElbow', 'rightWrist'],
    },
    primaryJoints: ['leftElbow', 'rightElbow'],
    defaultSide: 'right',
    minConfidence: 0.5,
    // Forearm tucked forward (~90° apparent Shoulder->Elbow->Wrist) opening outward toward ~130°.
    movementDirection: 'increasing',
    startingPosition: {
      angle: 90,
      tolerance: 15, // 75° to 105°
    },
    targetPosition: {
      angle: 130,
      tolerance: 15, // 115° to 145°
    },
    returnPosition: {
      angle: 95,
      tolerance: 15, // 80° to 110°
    },
    postureRules: {
      maxShoulderTiltRatio: 0.14,
      shoulderTiltWarning: 'Keep your shoulders level and your elbow tucked at your side.',
    },
    techniqueTips: [
      'Keep your elbow bent at 90° and tucked close against your waist.',
      'Rotate your forearm slowly outward without lifting your shoulder.',
      'Pause for 2 seconds at comfortable outer range without pain.',
      'Return forearm steadily across toward your torso.',
    ],
    feedbackRules: {
      start: 'Bend elbow at 90° tucked at your side to start.',
      moving: 'Rotate your forearm steadily outward while keeping elbow tucked.',
      target: 'Target external rotation reached. Hold briefly, then return.',
      returning: 'Rotate forearm smoothly back to starting alignment.',
      incomplete: 'Returned inward before reaching target rotation range.',
      lowConfidence: 'Keep shoulder, elbow, and wrist clearly visible to camera.',
      invalid: 'Cannot detect arm landmarks. Step into clear camera view.',
    },
    voiceCues: {
      enabled: 'Voice guidance on. Keep your elbow bent and close to your side.',
      moving: 'Rotate your forearm outward slowly.',
      target: 'Hold briefly, then return smoothly.',
      returning: 'Slowly return to the starting position.',
      posture: ['Keep your elbow close to your body.', 'Avoid moving your upper arm.'],
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      lowConfidence: 'Please keep your shoulder, elbow, and wrist clearly visible.',
    },
  },

  'glute-bridge-pelvic-tilt': {
    id: 'glute-bridge-pelvic-tilt',
    name: 'Glute Bridge & Pelvic Tilt',
    isActive: false,
    description:
      'Restore pelvic stability and strengthen posterior chain by lifting hips into alignment with thighs and torso.',
    requiredLandmarks: ['leftShoulder', 'leftHip', 'leftKnee'],
    sideRequiredLandmarks: {
      left: ['leftShoulder', 'leftHip', 'leftKnee'],
      right: ['rightShoulder', 'rightHip', 'rightKnee'],
    },
    primaryJoints: ['leftHip', 'rightHip'],
    defaultSide: 'left',
    minConfidence: 0.5,
    // Supine knees bent: Shoulder->Hip->Knee starts near 130°, extends to straight line (~170°) at top of bridge.
    movementDirection: 'increasing',
    startingPosition: {
      angle: 130,
      tolerance: 15, // 115° to 145°
    },
    targetPosition: {
      angle: 170,
      tolerance: 12, // 158° to 180°
    },
    returnPosition: {
      angle: 135,
      tolerance: 15, // 120° to 150°
    },
    postureRules: {
      maxBilateralHipDiff: 20,
      asymmetryWarning: 'Lift both hips evenly without tilting your pelvis.',
    },
    techniqueTips: [
      'Lie on your back with knees bent and feet flat, hip-width apart.',
      'Engage your core and gently press your lower back into the mat.',
      'Drive through your heels to lift hips until shoulders, hips, and knees align.',
      'Squeeze glutes for 3 seconds at top, then lower vertebra by vertebra.',
    ],
    feedbackRules: {
      start: 'Lie on your back with knees bent and feet planted.',
      moving: 'Drive through your heels to lift hips into a straight bridge.',
      target: 'Bridge alignment reached. Squeeze glutes briefly, then lower.',
      returning: 'Lower hips smoothly back toward the floor.',
      incomplete: 'Hips lowered before reaching full bridge extension.',
      lowConfidence: 'Keep your side profile (shoulder, hip, knee) clearly visible.',
      invalid: 'Cannot detect hip bridge landmarks. Position camera from the side.',
    },
  },

  // ── Core biomechanical definitions preserved for direct runtime & unit tests ──

  'knee-flexion': {
    id: 'knee-flexion',
    name: 'Knee Flexion',
    description:
      'Bend the knee from an extended position toward 90 degrees under smooth control.',
    requiredLandmarks: ['leftHip', 'leftKnee', 'leftAnkle'],
    sideRequiredLandmarks: {
      left: ['leftHip', 'leftKnee', 'leftAnkle'],
      right: ['rightHip', 'rightKnee', 'rightAnkle'],
    },
    primaryJoints: ['leftKnee', 'rightKnee'],
    defaultSide: 'left',
    minConfidence: 0.5,
    movementDirection: 'decreasing',
    startingPosition: {
      angle: 170,
      tolerance: 15, // 155° to 180°
    },
    targetPosition: {
      angle: 90,
      tolerance: 15, // 75° to 105°
    },
    returnPosition: {
      angle: 165,
      tolerance: 15, // 150° to 180°
    },
    techniqueTips: [
      'Begin with your leg comfortably extended.',
      'Bend the knee smoothly toward 90 degrees without twisting your hip.',
      'Pause briefly at target flexion, then extend back to start.',
    ],
    feedbackRules: {
      start: 'Extend leg comfortably into starting position.',
      moving: 'Smoothly bend your knee toward 90 degrees.',
      target: 'Target angle reached. Hold briefly, then return.',
      returning: 'Extend your knee steadily back to the start.',
      incomplete: 'Return detected before reaching target angle.',
      lowConfidence: 'Reposition so your knee and ankle are fully visible.',
      invalid: 'Cannot detect leg landmarks. Please step into frame.',
    },
  },

  'shoulder-raise': {
    id: 'shoulder-raise',
    name: 'Shoulder Raise',
    description:
      'Raise your arm forward or lateral from your side up to shoulder level (90 degrees).',
    requiredLandmarks: ['leftElbow', 'leftShoulder', 'leftHip'],
    sideRequiredLandmarks: {
      left: ['leftElbow', 'leftShoulder', 'leftHip'],
      right: ['rightElbow', 'rightShoulder', 'rightHip'],
    },
    primaryJoints: ['leftShoulder', 'rightShoulder'],
    defaultSide: 'left',
    minConfidence: 0.5,
    movementDirection: 'increasing',
    startingPosition: {
      angle: 25,
      tolerance: 15, // 10° to 40°
    },
    targetPosition: {
      angle: 90,
      tolerance: 15, // 75° to 105°
    },
    returnPosition: {
      angle: 30,
      tolerance: 15, // 15° to 45°
    },
    techniqueTips: [
      'Stand upright with arms relaxed at your sides.',
      'Raise arm smoothly to shoulder height (90°) with controlled tempo.',
      'Avoid shrugging your shoulder toward your ear.',
    ],
    feedbackRules: {
      start: 'Rest your arm at your side to begin.',
      moving: 'Steadily raise your arm toward shoulder level.',
      target: 'Target elevation reached. Controlled pause before lowering.',
      returning: 'Smoothly lower your arm back to your side.',
      incomplete: 'Arm lowered before reaching target height.',
      lowConfidence: 'Ensure your shoulder and arm are in clear view.',
      invalid: 'Cannot detect shoulder landmarks. Adjust camera view.',
    },
  },

  squat: {
    id: 'squat',
    name: 'Squat',
    description:
      'Lower hips by bending knees and hips toward 90 degrees while keeping torso balanced.',
    requiredLandmarks: [
      'leftHip',
      'rightHip',
      'leftKnee',
      'rightKnee',
      'leftAnkle',
      'rightAnkle',
    ],
    primaryJoints: ['leftKnee', 'rightKnee'],
    defaultSide: 'both',
    minConfidence: 0.5,
    movementDirection: 'decreasing',
    startingPosition: {
      angle: 170,
      tolerance: 12, // 158° to 180°
    },
    targetPosition: {
      angle: 95,
      tolerance: 15, // 80° to 110°
    },
    returnPosition: {
      angle: 165,
      tolerance: 12, // 153° to 180°
    },
    postureRules: {
      minHipAngle: 60,
      excessiveLeanWarning: 'Keep chest lifted and avoid leaning too far forward.',
    },
    techniqueTips: [
      'Stand tall with feet shoulder-width apart.',
      'Lower hips smoothly while keeping knees aligned over toes.',
      'Keep chest lifted to avoid excessive forward torso lean.',
      'Drive through your heels to stand upright.',
    ],
    feedbackRules: {
      start: 'Stand tall with feet shoulder-width apart.',
      moving: 'Lower hips smoothly, keeping knees aligned over toes.',
      target: 'Depth reached. Drive through your heels to stand up.',
      returning: 'Rising back up to tall standing position.',
      incomplete: 'Return started before reaching target squat depth.',
      lowConfidence: 'Ensure hips, knees, and feet are visible in frame.',
      invalid: 'Full body landmarks not detected. Step back slightly.',
    },
  },

  'shoulder-abduction': {
    id: 'shoulder-abduction',
    name: 'Shoulder Abduction',
    description:
      'Raise your arm laterally from your side up to shoulder level (90 degrees).',
    requiredLandmarks: ['leftShoulder', 'leftElbow'],
    sideRequiredLandmarks: {
      left: ['leftShoulder', 'leftElbow'],
      right: ['rightShoulder', 'rightElbow'],
    },
    primaryJoints: ['leftShoulder', 'rightShoulder'],
    defaultSide: 'left',
    minConfidence: 0.5,
    movementDirection: 'increasing',
    startingPosition: {
      angle: 25,
      tolerance: 15, // 10° to 40°
    },
    targetPosition: {
      angle: 90,
      tolerance: 15, // 75° to 105°
    },
    returnPosition: {
      angle: 30,
      tolerance: 15, // 15° to 45°
    },
    techniqueTips: [
      'Rest arm naturally at your side to begin.',
      'Abduct arm outward smoothly toward 90° shoulder height.',
      'Lower slowly back to your side without leaning your torso.',
    ],
    feedbackRules: {
      start: 'Rest your arm at your side to begin.',
      moving: 'Raise arm smoothly outward toward shoulder level.',
      target: 'Target elevation reached. Controlled pause before lowering.',
      returning: 'Smoothly lower your arm back to your side.',
      incomplete: 'Arm lowered before reaching target abduction height.',
      lowConfidence: 'Ensure your shoulder and arm are in clear view.',
      invalid: 'Cannot detect shoulder landmarks. Adjust camera view.',
    },
  },
};

export const ACTIVE_EXERCISE_SLUGS = [
  'shoulder-abduction-scapular',
  'shoulder-external-rotation',
];

export const INACTIVE_EXERCISE_SLUGS = [
  'seated-knee-extension',
  'supine-straight-leg-raise',
  'wall-slide-squat',
  'glute-bridge-pelvic-tilt',
];

export const SEEDED_EXERCISE_SLUGS = [
  'seated-knee-extension',
  'supine-straight-leg-raise',
  'wall-slide-squat',
  'shoulder-abduction-scapular',
  'shoulder-external-rotation',
  'glute-bridge-pelvic-tilt',
];

/**
 * Retrieve an exercise configuration by id or slug.
 * Returns null if the exercise is unknown or unsupported (never silently falls back to knee-flexion).
 *
 * @param {string|null|undefined} exerciseId
 * @returns {object|null}
 */
export function getExerciseDefinition(exerciseId) {
  if (!exerciseId || typeof exerciseId !== 'string') return null;
  const key = exerciseId.trim().toLowerCase();
  if (!key) return null;

  if (EXERCISE_DEFINITIONS[key]) {
    return EXERCISE_DEFINITIONS[key];
  }
  return null;
}

/**
 * Single authoritative exercise activation & AI support decision.
 * Honors explicit backend catalog/prescription activation status when present
 * (preserving Admin Exercise Management overrides), falling back to local
 * registry defaults only when no backend status was provided.
 *
 * @param {string|object|null|undefined} exerciseOrSlug
 * @param {object|Array|Map|null} [catalogSource=null]
 * @returns {{ slug: string|null, isActive: boolean, isSupported: boolean, isAvailable: boolean, source: 'catalog'|'fallback' }}
 */
export function resolveExerciseActivation(exerciseOrSlug, catalogSource = null) {
  let slug = null;
  let explicitStatus = null;

  if (typeof exerciseOrSlug === 'string') {
    slug = exerciseOrSlug.trim().toLowerCase() || null;
  } else if (exerciseOrSlug && typeof exerciseOrSlug === 'object') {
    const rawSlug = exerciseOrSlug.exercise_slug || exerciseOrSlug.slug || exerciseOrSlug.exercise_id;
    slug = typeof rawSlug === 'string' ? rawSlug.trim().toLowerCase() || null : null;
    if (typeof exerciseOrSlug.exercise_is_active === 'boolean') {
      explicitStatus = exerciseOrSlug.exercise_is_active;
    } else if (typeof exerciseOrSlug.is_active === 'boolean') {
      explicitStatus = exerciseOrSlug.is_active;
    }
  }

  if (catalogSource && typeof catalogSource === 'object') {
    if (Array.isArray(catalogSource) && slug) {
      const match = catalogSource.find(
        (item) => String(item?.slug || item?.exercise_slug || '').trim().toLowerCase() === slug
      );
      if (match) {
        if (typeof match.is_active === 'boolean') explicitStatus = match.is_active;
        else if (typeof match.exercise_is_active === 'boolean') explicitStatus = match.exercise_is_active;
      }
    } else if (catalogSource instanceof Map && slug) {
      const match = catalogSource.get(slug);
      if (match && typeof match.is_active === 'boolean') explicitStatus = match.is_active;
      else if (typeof match === 'boolean') explicitStatus = match;
    } else {
      if (typeof catalogSource.exercise_is_active === 'boolean') {
        explicitStatus = catalogSource.exercise_is_active;
      } else if (typeof catalogSource.is_active === 'boolean') {
        explicitStatus = catalogSource.is_active;
      }
    }
  }

  const def = slug ? getExerciseDefinition(slug) : null;
  const isSupported = Boolean(def);
  if (typeof explicitStatus === 'boolean') {
    return {
      slug,
      isActive: explicitStatus,
      isSupported,
      isAvailable: explicitStatus && isSupported,
      source: 'catalog',
    };
  }

  const fallbackActive = Boolean(slug && !INACTIVE_EXERCISE_SLUGS.includes(slug) && def && def.isActive === true);
  return {
    slug,
    isActive: fallbackActive,
    isSupported,
    isAvailable: fallbackActive && isSupported,
    source: 'fallback',
  };
}

/**
 * Return true only if the exercise is active according to the authoritative decision
 * (backend catalog / Admin override when provided, else local registry baseline).
 * @param {string|object|null|undefined} exerciseId
 * @param {object|Array|Map|null} [catalogDoc=null]
 * @returns {boolean}
 */
export function isExerciseActive(exerciseId, catalogDoc = null) {
  return resolveExerciseActivation(exerciseId, catalogDoc).isActive;
}

/**
 * Return all currently active exercise definitions.
 * @returns {object[]}
 */
export function getActiveExerciseDefinitions() {
  return ACTIVE_EXERCISE_SLUGS.map((slug) => EXERCISE_DEFINITIONS[slug]).filter(Boolean);
}

/**
 * Resolve structured session parameters strictly from the selected exercise/prescription.
 * Returns invalid config if no exercise was selected, unsupported, or temporarily inactive.
 * @param {object|null|undefined} prescription
 * @returns {object}
 */
export function resolveSessionConfig(prescription) {
  if (!prescription || (!prescription.exercise_slug && !prescription.exercise_id && !prescription.slug)) {
    return { valid: false, reason: 'not_selected', slug: null, definition: null };
  }

  const slug = prescription.exercise_slug || prescription.slug || prescription.exercise_id;
  const definition = getExerciseDefinition(slug);
  if (!definition) {
    return {
      valid: false,
      reason: 'unsupported_exercise',
      slug,
      exerciseName: prescription.exercise_name || prescription.name || slug,
      definition: null,
    };
  }
  const activation = resolveExerciseActivation(slug, prescription);
  if (!activation.isActive) {
    return {
      valid: false,
      reason: 'inactive_exercise',
      slug,
      exerciseName: prescription.exercise_name || prescription.name || definition.name || slug,
      exerciseIsActive: false,
      definition: null,
    };
  }

  const targetReps =
    prescription.prescribed_reps > 0 ? Number(prescription.prescribed_reps) : 10;
  const targetSets =
    prescription.prescribed_sets > 0 ? Number(prescription.prescribed_sets) : 3;
  const tips =
    Array.isArray(prescription.technique_tips) && prescription.technique_tips.length > 0
      ? prescription.technique_tips
      : definition.techniqueTips || [];

  return {
    valid: true,
    exerciseId: prescription.exercise_id || slug,
    exerciseSlug: slug,
    exerciseName: prescription.exercise_name || prescription.name || definition.name,
    exerciseIsActive: activation.isActive,
    catalogDoc: { slug, is_active: activation.isActive },
    assignmentId: prescription.is_prescribed ? prescription.id || null : null,
    targetReps,
    targetSets,
    targetRomDegrees: prescription.target_rom_degrees ?? definition.targetPosition?.angle ?? null,
    targetHoldSeconds: prescription.target_hold_seconds ?? null,
    clinicianNotes: prescription.custom_instructions || null,
    affectedSide: prescription.affected_side || null,
    techniqueTips: tips,
    definition,
  };
}

/**
 * Return true if the exercise slug/id has a registered biomechanical definition.
 * @param {string|null|undefined} exerciseId
 * @returns {boolean}
 */
export function isSupportedExercise(exerciseId) {
  return getExerciseDefinition(exerciseId) !== null;
}

/**
 * Build a structured session navigation payload from a catalog exercise card,
 * preserving authoritative backend activation metadata cleanly.
 * @param {object|null|undefined} exercise
 * @returns {object|null}
 */
export function buildSessionPayloadFromExercise(exercise) {
  if (!exercise) return null;
  const activation = resolveExerciseActivation(exercise.slug, exercise);
  return {
    exercise_id: exercise.id || exercise.slug,
    exercise_slug: exercise.slug,
    exercise_name: exercise.name || exercise.title,
    prescribed_reps: Number(exercise.default_reps) || 10,
    prescribed_sets: Number(exercise.default_sets) || 3,
    target_rom_degrees: exercise.target_angle_max ?? null,
    target_hold_seconds: exercise.target_hold_seconds ?? null,
    target_joint: exercise.targetJoint || null,
    technique_tips: Array.isArray(exercise.technique_tips) ? exercise.technique_tips : [],
    description: exercise.description || null,
    is_active: activation.isActive,
    exercise_is_active: activation.isActive,
    is_prescribed: false,
  };
}

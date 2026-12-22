/**
 * Bilingual AI Rehabilitation Voice Coach Content (English & Natural Telugu).
 *
 * All coaching phrases avoid medical diagnosis, clinical clearance promises, or
 * encouraging movement through pain. Exercise guidance strictly reflects the
 * active exercise definition and physiotherapist-prescribed parameters.
 */

export const SUPPORTED_COACH_LANGUAGES = {
  EN: 'en',
  TE: 'te',
  AUTO: 'auto',
};

export const BILINGUAL_GENERAL_CUES = {
  en: {
    sessionStart: 'Starting your guided exercise. Move smoothly within a comfortable range.',
    paused: 'Exercise paused. Take a short rest and resume when ready.',
    resumed: 'Resuming exercise. Begin your next repetition steadily.',
    stopped: 'Stopping your exercise session now.',
    painPause:
      'Exercise paused right away because you reported pain. Please stop moving and rest. Only continue if you feel comfortable, or consult your physiotherapist.',
    painResumeConfirmRequired:
      'Safety check: Please tap Confirm Pain-Free to resume after a pain pause.',
    restAck: 'Take a rest now. Resume whenever you feel ready.',
    switchedToTelugu: 'Switching voice guidance to Telugu.',
    switchedToEnglish: 'Switching voice guidance to English.',
    voiceEnabled: 'Voice guidance on. Follow one movement cue at a time.',
    unknownCommand: 'Sorry, I did not catch that command. Try Pause, Repeat, or How many reps left.',
    teluguVoiceUnavailableAudio:
      'Telugu spoken voice is unavailable on this device. Telugu instructions are displayed on screen.',
    lowConfidence: 'I cannot see your arm clearly. Keep your upper body well-lit in the camera frame.',
    cameraUnstable: 'Camera view shifted. Hold steady so tracking stays accurate.',
    speedTooFast: 'Slow down slightly and keep the movement steady and controlled.',
    incompleteRep: 'Try reaching the full target range before returning.',
    teluguVoiceMissingNotice:
      'Telugu spoken voice is not installed on this browser/device. Showing Telugu text captions with English voice support.',
    defaultStartTip: 'Rest comfortably in starting position to begin.',
    noActiveInstruction: 'Start moving slowly when ready, or ask me how to perform this exercise.',
  },
  te: {
    sessionStart: 'వ్యాయామం ప్రారంభిస్తున్నాము. సౌకర్యవంతమైన పరిధిలో నెమ్మదిగా కదలండి.',
    paused: 'వ్యాయామం ఆపబడింది. కొద్దిసేపు విశ్రాంతి తీసుకొని, సిద్ధమైనప్పుడు కొనసాగించండి.',
    resumed: 'వ్యాయామం మళ్లీ ప్రారంభమవుతోంది. తదుపరి రిపిటీషన్ నెమ్మదిగా చేయండి.',
    stopped: 'వ్యాయామ సెషన్‌ను ఇప్పుడు ఆపుతున్నాము.',
    painPause:
      'మీకు నొప్పిగా ఉందని చెప్పినందున వ్యాయామాన్ని వెంటనే ఆపాము. దయచేసి కదలిక ఆపి విశ్రాంతి తీసుకోండి. పూర్తిగా సౌకర్యంగా ఉంటేనే కొనసాగించండి లేదా మీ ఫిజియోథెరపిస్ట్‌ను సంప్రదించండి.',
    painResumeConfirmRequired:
      'భద్రతా సూచన: నొప్పి తర్వాత మళ్లీ ప్రారంభించడానికి స్క్రీన్‌పై నిర్ధారించండి.',
    restAck: 'కొద్దిసేపు విశ్రాంతి తీసుకోండి. సిద్ధమైనప్పుడు మళ్లీ కొనసాగించండి.',
    switchedToTelugu: 'సరే, ఇక నుండి తెలుగులో మార్గదర్శనం ఇస్తాను.',
    switchedToEnglish: 'Sure, switching voice guidance to English.',
    voiceEnabled: 'వాయిస్ గైడెన్స్ ఆన్ అయింది. ఒక్కో సూచనను నెమ్మదిగా అనుసరించండి.',
    unknownCommand: 'క్షమించండి, ఆ మాట స్పష్టంగా వినిపించలేదు. పాజ్, రిపీట్ లేదా ఎన్ని మిగిలాయి అని అడగండి.',
    lowConfidence: 'మీ చేయి స్పష్టంగా కనిపించడం లేదు. దయచేసి మంచి వెలుతురులో కెమెరా ముందు నిలబడండి.',
    cameraUnstable: 'కెమెరా కదలిక ఎక్కువగా ఉంది. దయచేసి స్థిరంగా నిలబడండి.',
    speedTooFast: 'దయచేసి కొంచెం నెమ్మదిగా, నియంత్రణతో కదలండి.',
    incompleteRep: 'వెనక్కి దించే ముందు లక్ష్య ఎత్తు వరకు పూర్తిగా ఎత్తండి.',
    teluguVoiceMissingNotice:
      'ఈ బ్రౌజర్ లేదా పరికరంలో తెలుగు వాయిస్ అందుబాటులో లేదు. తెలుగు సూచనలు స్క్రీన్‌పై చూపబడుతున్నాయి.',
    defaultStartTip: 'ప్రారంభించడానికి మొదటి స్థానంలో సౌకర్యవంతంగా నిలబడండి.',
    noActiveInstruction: 'సిద్ధమైనప్పుడు నెమ్మదిగా వ్యాయామం ప్రారంభించండి లేదా సందేహం అడగండి.',
  },
};

export const BILINGUAL_EXERCISE_CUES = {
  'shoulder-abduction-scapular': {
    en: {
      // Exact existing Phase 12 strings preserved cleanly
      enabled: 'Voice guidance on. Stand or sit upright with your arm at your side.',
      prepare: 'Stand upright with your shoulders relaxed and arm resting at your side.',
      moving: 'Slowly raise your arm diagonally.',
      target: 'Hold briefly at shoulder height.',
      returning: 'Slowly lower your arm.',
      posture: ['Keep your body upright.', 'Keep your shoulder relaxed.', 'Avoid leaning sideways.'],
      shoulderTilt: 'Avoid leaning sideways and keep your shoulders level.',
      speedWarning: 'Control the lowering movement.',
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      routineCompleted: 'All prescribed sets completed. Great effort today!',
      lowConfidence: 'Please keep your shoulder and arm clearly visible.',
    },
    te: {
      enabled: 'వాయిస్ గైడెన్స్ ఆన్ అయింది. నడుము నిటారుగా ఉంచి చేతిని పక్కన విశ్రాంతిగా ఉంచండి.',
      prepare: 'నిటారుగా నిలబడి, మీ భుజాన్ని విశ్రాంతిగా ఉంచి చేతిని పక్కన ఉంచండి.',
      moving: 'మీ చేతిని మెల్లగా పక్కనుండి పైకి ఎత్తండి.',
      target: 'భుజం ఎత్తులో ఒక్క క్షణం స్థిరంగా ఆపండి.',
      returning: 'చేతిని మెల్లగా కిందకు దించండి.',
      posture: [
        'మీ శరీరాన్ని నిటారుగా ఉంచండి.',
        'మీ భుజాన్ని విశ్రాంతిగా ఉంచండి.',
        'పక్కకు వంగకండి.',
      ],
      shoulderTilt: 'పక్కకు వంగకండి, రెండు భుజాలను సమానంగా ఉంచండి.',
      speedWarning: 'చేతిని మెల్లగా, నియంత్రణతో కిందకు దించండి.',
      repCompleted: 'చాలా బాగా చేశారు.',
      setCompleted: 'సెట్ పూర్తయింది. కొద్దిసేపు విశ్రాంతి తీసుకోండి.',
      routineCompleted: 'అన్ని సెట్లు పూర్తయ్యాయి. చాలా బాగుంది!',
      lowConfidence: 'మీ భుజం మరియు చేయి కెమెరాలో స్పష్టంగా కనిపించేలా చూసుకోండి.',
    },
  },
  'shoulder-external-rotation': {
    en: {
      // Exact existing Phase 12 strings preserved cleanly
      enabled: 'Voice guidance on. Keep your elbow bent and close to your side.',
      prepare: 'Bend your elbow at 90 degrees and keep it gently tucked at your side.',
      moving: 'Rotate your forearm outward slowly.',
      target: 'Hold briefly, then return smoothly.',
      returning: 'Slowly return to the starting position.',
      posture: ['Keep your elbow close to your body.', 'Avoid moving your upper arm.'],
      shoulderTilt: 'Keep your shoulders level and avoid leaning sideways.',
      speedWarning: 'Control the return rotation slowly.',
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      routineCompleted: 'All prescribed sets completed. Great effort today!',
      lowConfidence: 'Please keep your shoulder, elbow, and wrist clearly visible.',
    },
    te: {
      enabled: 'వాయిస్ గైడెన్స్ ఆన్ అయింది. మీ మోచేతిని శరీరానికి దగ్గరగా ఉంచి 90 డిగ్రీలు వంచండి.',
      prepare: 'మోచేతిని శరీరానికి దగ్గరగా ఉంచి, ముంజేతిని ముందుకు ఉంచండి.',
      moving: 'మీ ముంజేతిని మెల్లగా బయటకు తిప్పండి.',
      target: 'బయట స్థానంలో ఒక్క క్షణం ఆపి, మెల్లగా వెనక్కి తీసుకురండి.',
      returning: 'చేతిని మెల్లగా మొదటి స్థానానికి తీసుకురండి.',
      posture: [
        'మీ మోచేతిని శరీరానికి దగ్గరగా ఉంచండి.',
        'పై చేతిని కదపకుండా ఉంచండి.',
        'మీ భుజాన్ని విశ్రాంతిగా ఉంచండి.',
      ],
      shoulderTilt: 'భుజాలను సమానంగా ఉంచి పక్కకు వంగకండి.',
      speedWarning: 'చేతిని మెల్లగా, నియంత్రణతో వెనక్కి తీసుకురండి.',
      repCompleted: 'చాలా బాగా చేశారు.',
      setCompleted: 'సెట్ పూర్తయింది. కొద్దిసేపు విశ్రాంతి తీసుకోండి.',
      routineCompleted: 'అన్ని సెట్లు పూర్తయ్యాయి. చాలా బాగుంది!',
      lowConfidence: 'మీ భుజం, మోచేయి మరియు మణికట్టు కెమెరాలో స్పష్టంగా కనిపించేలా చూసుకోండి.',
    },
  },
  'glute-bridge-pelvic-tilt': {
    en: {
      enabled: 'Voice guidance on. Lie on your back with knees bent and feet planted.',
      prepare: 'Lie on your back with knees bent and feet flat, hip-width apart.',
      moving: 'Drive through your heels to lift hips into a straight bridge.',
      target: 'Bridge alignment reached. Squeeze glutes briefly, then lower.',
      returning: 'Lower hips smoothly back toward the floor.',
      posture: ['Lift both hips evenly without tilting your pelvis.', 'Keep your core gently engaged.'],
      shoulderTilt: 'Lift both hips evenly without tilting your pelvis.',
      speedWarning: 'Lower your hips slowly under control.',
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      routineCompleted: 'All prescribed sets completed. Great effort today!',
      lowConfidence: 'Keep your side profile (shoulder, hip, knee) clearly visible.',
    },
    te: {
      enabled: 'వాయిస్ గైడెన్స్ ఆన్ అయింది. వెల్లకిలా పడుకొని మోకాళ్లను వంచి పాదాలను నేలపై ఉంచండి.',
      prepare: 'వెల్లకిలా పడుకొని మోకాళ్లను వంచి, రెండు పాదాలను సమానంగా నేలపై ఉంచండి.',
      moving: 'మడమలపై ఒత్తిడి వేస్తూ తుంటిని నెమ్మదిగా పైకి ఎత్తండి.',
      target: 'భుజాలు, తుంటి మరియు మోకాళ్లు ఒకే సరళ రేఖలోకి వచ్చాక ఒక్క క్షణం ఆపండి.',
      returning: 'తుంటిని మెల్లగా, నియంత్రణతో కిందకు నేలపై దించండి.',
      posture: [
        'రెండు తుంటి భాగాలను ఒకేలా సమానంగా పైకి ఎత్తండి.',
        'నడుమును మెల్లగా నియంత్రణలో ఉంచండి.',
      ],
      shoulderTilt: 'కటి వంగకుండా రెండు తుంటి భాగాలను సమానంగా ఎత్తండి.',
      speedWarning: 'తుంటిని మెల్లగా, నియంత్రణతో కిందకు దించండి.',
      repCompleted: 'చాలా బాగా చేశారు.',
      setCompleted: 'సెట్ పూర్తయింది. కొద్దిసేపు విశ్రాంతి తీసుకోండి.',
      routineCompleted: 'అన్ని సెట్లు పూర్తయ్యాయి. చాలా బాగుంది!',
      lowConfidence: 'మీ భుజం, తుంటి మరియు మోకాలు పక్క నుండి కెమెరాలో స్పష్టంగా కనిపించేలా ఉంచండి.',
    },
  },
  'seated-knee-extension': {
    en: {
      enabled: 'Voice guidance on. Sit upright with your back supported.',
      prepare: 'Sit upright in your chair with knees bent comfortably.',
      moving: 'Slowly straighten your knee forward.',
      target: 'Hold briefly with leg straight.',
      returning: 'Lower your foot slowly back down.',
      posture: ['Sit upright with your back supported against the chair.'],
      shoulderTilt: 'Sit upright with your back supported against the chair.',
      speedWarning: 'Lower your leg slowly with control.',
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      routineCompleted: 'All prescribed sets completed. Great effort today!',
      lowConfidence: 'Keep your hip, knee, and ankle clearly visible from the side.',
    },
    te: {
      enabled: 'వాయిస్ గైడెన్స్ ఆన్ అయింది. కుర్చీలో నిటారుగా కూర్చోండి.',
      prepare: 'కుర్చీలో నడుము నిటారుగా ఆనించి సౌకర్యవంతంగా కూర్చోండి.',
      moving: 'మీ మోకాలిని నెమ్మదిగా ముందుకు చాపండి.',
      target: 'కాలు నిటారుగా అయిన తర్వాత ఒక్క క్షణం ఆపండి.',
      returning: 'పాదాన్ని మెల్లగా కిందకు దించండి.',
      posture: ['మీ వీపును కుర్చీకి ఆనించి నిటారుగా కూర్చోండి.'],
      shoulderTilt: 'మీ వీపును కుర్చీకి ఆనించి నిటారుగా కూర్చోండి.',
      speedWarning: 'కాలిని మెల్లగా, నియంత్రణతో కిందకు దించండి.',
      repCompleted: 'చాలా బాగా చేశారు.',
      setCompleted: 'సెట్ పూర్తయింది. కొద్దిసేపు విశ్రాంతి తీసుకోండి.',
      routineCompleted: 'అన్ని సెట్లు పూర్తయ్యాయి. చాలా బాగుంది!',
      lowConfidence: 'మీ తుంటి, మోకాలు మరియు చీలమండ పక్క నుండి స్పష్టంగా కనిపించేలా ఉంచండి.',
    },
  },
  'supine-straight-leg-raise': {
    en: {
      enabled: 'Voice guidance on. Lie flat on your back with leg straight.',
      prepare: 'Lie on your back with your working leg straight.',
      moving: 'Lift your straight leg slowly upward.',
      target: 'Hold briefly at the comfortable height.',
      returning: 'Lower your leg smoothly back down.',
      posture: ['Keep your knee straight during the lift.'],
      shoulderTilt: 'Keep your knee straight during the lift.',
      speedWarning: 'Lower your leg slowly under control.',
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      routineCompleted: 'All prescribed sets completed. Great effort today!',
      lowConfidence: 'Keep your shoulder, hip, and knee clearly visible.',
    },
    te: {
      enabled: 'వాయిస్ గైడెన్స్ ఆన్ అయింది. వెల్లకిలా పడుకొని కాలిని నిటారుగా ఉంచండి.',
      prepare: 'వెల్లకిలా పడుకొని వ్యాయామం చేసే కాలిని నిటారుగా ఉంచండి.',
      moving: 'నిటారుగా ఉన్న కాలిని మెల్లగా పైకి ఎత్తండి.',
      target: 'సౌకర్యవంతమైన ఎత్తులో ఒక్క క్షణం ఆపండి.',
      returning: 'కాలిని మెల్లగా కిందకు దించండి.',
      posture: ['కాలిని ఎత్తేటప్పుడు మోకాలిని నిటారుగా ఉంచండి.'],
      shoulderTilt: 'కాలిని ఎత్తేటప్పుడు మోకాలిని నిటారుగా ఉంచండి.',
      speedWarning: 'కాలిని మెల్లగా, నియంత్రణతో కిందకు దించండి.',
      repCompleted: 'చాలా బాగా చేశారు.',
      setCompleted: 'సెట్ పూర్తయింది. కొద్దిసేపు విశ్రాంతి తీసుకోండి.',
      routineCompleted: 'అన్ని సెట్లు పూర్తయ్యాయి. చాలా బాగుంది!',
      lowConfidence: 'మీ భుజం, తుంటి మరియు మోకాలు కెమెరాలో స్పష్టంగా కనిపించేలా చూసుకోండి.',
    },
  },
  'wall-slide-squat': {
    en: {
      enabled: 'Voice guidance on. Stand with your back resting against the wall.',
      prepare: 'Stand upright with your back against the wall and feet shoulder-width apart.',
      moving: 'Slide down the wall slowly by bending your knees.',
      target: 'Hold briefly in a comfortable squat position.',
      returning: 'Push through your heels to slide smoothly back up.',
      posture: ['Keep your chest upright and knees aligned over your toes.'],
      shoulderTilt: 'Keep your chest upright and knees aligned over your toes.',
      speedWarning: 'Control the downward slide smoothly.',
      repCompleted: 'Good repetition.',
      setCompleted: 'Set completed. Take a short rest.',
      routineCompleted: 'All prescribed sets completed. Great effort today!',
      lowConfidence: 'Keep your full body clearly visible in the camera frame.',
    },
    te: {
      enabled: 'వాయిస్ గైడెన్స్ ఆన్ అయింది. గోడకు వీపు ఆనించి నిటారుగా నిలబడండి.',
      prepare: 'గోడకు వీపు ఆనించి, పాదాలను భుజాల వెడల్పులో ఉంచి నిటారుగా నిలబడండి.',
      moving: 'మోకాళ్లను వంచుతూ గోడ వెంట మెల్లగా కిందకు జారండి.',
      target: 'సౌకర్యవంతమైన స్థితిలో ఒక్క క్షణం ఆపండి.',
      returning: 'మడమలపై ఒత్తిడి వేస్తూ మెల్లగా పైకి లేవండి.',
      posture: ['ఛాతీని నిటారుగా ఉంచి మోకాళ్లు పాదాల దిశలో ఉండేలా చూసుకోండి.'],
      shoulderTilt: 'ఛాతీని నిటారుగా ఉంచి మోకాళ్లు పాదాల దిశలో ఉండేలా చూసుకోండి.',
      speedWarning: 'కిందకు జారేటప్పుడు నెమ్మదిగా, నియంత్రణతో చేయండి.',
      repCompleted: 'చాలా బాగా చేశారు.',
      setCompleted: 'సెట్ పూర్తయింది. కొద్దిసేపు విశ్రాంతి తీసుకోండి.',
      routineCompleted: 'అన్ని సెట్లు పూర్తయ్యాయి. చాలా బాగుంది!',
      lowConfidence: 'మీ పూర్తి శరీరం కెమెరాలో స్పష్టంగా కనిపించేలా చూసుకోండి.',
    },
  },
};

/**
 * Translate a known English ExerciseAnalyzer posture alert into natural English/Telugu cues.
 */
export function resolvePostureCueText(postureAlert, exerciseSlug, lang = 'en') {
  const cues = BILINGUAL_EXERCISE_CUES[exerciseSlug]?.[lang] || BILINGUAL_EXERCISE_CUES[exerciseSlug]?.en;
  if (!cues) return null;
  const raw = String(postureAlert || '').toLowerCase();
  if (raw.includes('level') || raw.includes('shrug') || raw.includes('tilt') || raw.includes('leaning') || raw.includes('pelvis') || raw.includes('hips')) {
    return cues.shoulderTilt || cues.posture?.[0] || null;
  }
  if (raw.includes('elbow') || raw.includes('tucked') || raw.includes('upper arm') || raw.includes('chair') || raw.includes('knee') || raw.includes('back')) {
    return cues.posture?.[0] || null;
  }
  return cues.posture?.[0] || null;
}

/**
 * Build conversational coaching answers strictly from prescribed session context (no fabricated clinical claims).
 */
export function buildConversationalResponse(intent, context = {}, lang = 'en') {
  const isTe = lang === 'te';
  const exerciseName = context.exerciseName || (isTe ? 'మీ వ్యాయామం' : 'this exercise');
  const exerciseSlug = context.exerciseSlug || '';
  const targetReps = Math.max(1, Number(context.targetReps) || 10);
  const currentRepsInSet = Math.max(0, Number(context.currentRepsInSet) || 0);
  const currentSet = Math.max(1, Number(context.currentSet) || 1);
  const targetSets = Math.max(1, Number(context.targetSets) || 1);
  const repsLeftInSet = Math.max(0, targetReps - currentRepsInSet);
  const setsLeft = Math.max(0, targetSets - currentSet);
  const clinicianNotes = context.clinicianNotes ? String(context.clinicianNotes).trim() : '';
  const tips = Array.isArray(context.techniqueTips) ? context.techniqueTips.slice(0, 2) : [];

  switch (intent) {
    case 'EXPLAIN_EXERCISE': {
      const cues = BILINGUAL_EXERCISE_CUES[exerciseSlug]?.[isTe ? 'te' : 'en'];
      if (isTe) {
        const steps = cues
          ? `${cues.prepare} ${cues.moving} ${cues.returning}`
          : `${exerciseName} ను మెల్లగా మరియు నియంత్రణతో చేయండి.`;
        const extra = clinicianNotes ? ` డాక్టర్ సూచన: ${clinicianNotes}.` : '';
        return `${exerciseName}: ${steps}${extra}`;
      }
      const stepText = tips.length > 0 ? tips.join(' ') : (cues ? `${cues.prepare} ${cues.moving} ${cues.returning}` : '');
      const purpose =
        exerciseSlug === 'shoulder-external-rotation'
          ? 'This routine supports controlled rotator cuff stability without stressing your shoulder.'
          : exerciseSlug === 'shoulder-abduction-scapular'
          ? 'This routine practices comfortable overhead arm elevation in the scapular plane.'
          : 'This routine supports controlled joint mobility.';
      const noteText = clinicianNotes ? ` Clinician note: ${clinicianNotes}.` : '';
      return `${purpose} ${stepText}${noteText}`.trim();
    }

    case 'REPS_REMAINING': {
      if (isTe) {
        if (repsLeftInSet === 0 && setsLeft === 0) {
          return 'మీ లక్ష్య రిపిటీషన్లు పూర్తయ్యాయి. మీరు సెషన్ పూర్తి చేయవచ్చు.';
        }
        return `ఈ సెట్లో ఇంకా ${repsLeftInSet} రిపిటీషన్లు మిగిలి ఉన్నాయి. మొత్తం ${setsLeft} సెట్(లు) మిగిలి ఉన్నాయి.`;
      }
      if (repsLeftInSet === 0 && setsLeft === 0) {
        return 'You have completed all prescribed repetitions for this session.';
      }
      return `You have ${repsLeftInSet} repetition${repsLeftInSet === 1 ? '' : 's'} remaining in set ${currentSet} of ${targetSets}.`;
    }

    case 'WHEN_TO_REST': {
      if (isTe) {
        return `ప్రతి సెట్ (${targetReps} రిపిటీషన్లు) పూర్తయిన తర్వాత చిన్న విశ్రాంతి తీసుకోండి. మీకు అలసట లేదా నొప్పి అనిపిస్తే ఎప్పుడైనా విశ్రాంతి తీసుకోవచ్చు.`;
      }
      return `Take a short rest after finishing each set of ${targetReps} repetitions, or pause anytime you feel tired or notice pain.`;
    }

    case 'REPEAT_INSTRUCTION': {
      const last = context.lastInstruction;
      if (last) return last;
      const cues = BILINGUAL_EXERCISE_CUES[exerciseSlug]?.[isTe ? 'te' : 'en'];
      return cues?.prepare || BILINGUAL_GENERAL_CUES[isTe ? 'te' : 'en'].noActiveInstruction;
    }

    default:
      return BILINGUAL_GENERAL_CUES[isTe ? 'te' : 'en'].noActiveInstruction;
  }
}

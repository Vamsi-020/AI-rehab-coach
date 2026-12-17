/**
 * Rehabilitation Session Controller & Workflow Engine.
 *
 * Phase 14 & Phase 7: Connects the rehabilitation exercise pipeline
 * into a structured multi-set session workflow without fabricated metrics.
 */

import { logSession } from '../api/client.js';

export const SESSION_STATES = {
  READY: 'READY',
  STARTING: 'STARTING',
  ACTIVE: 'ACTIVE',
  PAUSED: 'PAUSED',
  COMPLETING: 'COMPLETING',
  COMPLETED: 'COMPLETED',
  CANCELLED: 'CANCELLED',
  ERROR: 'ERROR',
};

function generateClientSessionId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `sess-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export class SessionController {
  constructor(config = {}) {
    this.config = {
      exerciseId: config.exerciseId || 'seated-knee-extension',
      exerciseSlug: config.exerciseSlug || config.exerciseId || 'seated-knee-extension',
      exerciseName: config.exerciseName || 'Seated Knee Extension',
      assignmentId: config.assignmentId || null,
      targetReps: config.targetReps ?? 12,
      targetSets: config.targetSets ?? 3,
      currentSet: config.currentSet ?? 1,
      onStateChange: config.onStateChange || null,
      onResultsReady: config.onResultsReady || null,
      ...config,
    };

    // State machine status
    this.status = SESSION_STATES.READY;
    this.errorMessage = null;
    this.clientSessionId = generateClientSessionId();

    // Timing tracking
    this.startTime = null;
    this.endTime = null;
    this.activeDurationMs = 0;
    this.lastResumeTime = null;

    // Telemetry tracking (zero-initialized; null when unavailable in results)
    this.currentSet = Math.max(1, Number(this.config.currentSet) || 1);
    this.completedSets = 0;
    this.completedRepsInSet = 0;
    this.completedReps = 0;
    this.peakAngle = 0;
    this.movementScore = 0;
    this.measuredRepScores = [];
    this.lastScoredRepKey = null;
    this.qualityTelemetry = null;
    this.feedbackEvents = new Set();
    this.compensationFlags = new Set();
    this.sessionResults = null;

    // In-flight guard
    this.isSubmitting = false;
  }

  setState(newState, errorMessage = null) {
    this.status = newState;
    this.errorMessage = errorMessage;
    if (this.config.onStateChange) {
      this.config.onStateChange(this.status, {
        durationSec: this.getActiveDurationSec(),
        completedReps: this.completedReps,
        currentSet: this.currentSet,
        completedSets: this.completedSets,
        movementScore: this.movementScore > 0 ? this.movementScore : null,
        error: this.errorMessage,
      });
    }
  }

  start(now = performance.now()) {
    if (this.status !== SESSION_STATES.READY && this.status !== SESSION_STATES.CANCELLED) {
      return false;
    }

    this.setState(SESSION_STATES.STARTING);
    this.clientSessionId = generateClientSessionId();
    this.startTime = now;
    this.lastResumeTime = now;
    this.activeDurationMs = 0;
    this.currentSet = 1;
    this.completedSets = 0;
    this.completedRepsInSet = 0;
    this.completedReps = 0;
    this.peakAngle = 0;
    this.movementScore = 0;
    this.measuredRepScores = [];
    this.lastScoredRepKey = null;
    this.qualityTelemetry = null;
    this.feedbackEvents.clear();
    this.compensationFlags.clear();
    this.sessionResults = null;
    this.isSubmitting = false;

    this.setState(SESSION_STATES.ACTIVE);
    return true;
  }

  pause(now = performance.now()) {
    if (this.status !== SESSION_STATES.ACTIVE) {
      return false;
    }

    if (this.lastResumeTime !== null) {
      this.activeDurationMs += now - this.lastResumeTime;
      this.lastResumeTime = null;
    }

    this.setState(SESSION_STATES.PAUSED);
    return true;
  }

  resume(now = performance.now()) {
    if (this.status !== SESSION_STATES.PAUSED) {
      return false;
    }

    this.lastResumeTime = now;
    this.setState(SESSION_STATES.ACTIVE);
    return true;
  }

  cancel(now = performance.now()) {
    if (this.status === SESSION_STATES.COMPLETED || this.status === SESSION_STATES.COMPLETING) {
      return false;
    }

    if (this.lastResumeTime !== null) {
      this.activeDurationMs += now - this.lastResumeTime;
      this.lastResumeTime = null;
    }
    this.endTime = now;

    this.sessionResults = this.buildSessionResults(SESSION_STATES.CANCELLED);
    this.setState(SESSION_STATES.CANCELLED);
    return true;
  }

  /**
   * Advance multi-set progression when current set reaches target reps.
   * Returns true if a new set started, false if all prescribed sets are finished.
   */
  advanceSet(completedRepsOffset = 0) {
    if (this.status !== SESSION_STATES.ACTIVE && this.status !== SESSION_STATES.PAUSED) {
      return false;
    }
    this.completedSets = Math.min(this.config.targetSets, this.completedSets + 1);
    if (this.currentSet < this.config.targetSets) {
      this.currentSet += 1;
      this.completedRepsInSet = 0;
      if (completedRepsOffset > 0) {
        this.completedReps = Math.max(this.completedReps, completedRepsOffset);
      }
      return true;
    }
    return false;
  }

  hasMeasuredMovement() {
    return this.completedReps > 0 || this.movementScore > 0 || this.peakAngle > 0;
  }

  async complete(options = {}) {
    // 1. Prevent duplicate completion / duplicate submissions
    if (
      this.isSubmitting ||
      this.status === SESSION_STATES.COMPLETING ||
      this.status === SESSION_STATES.COMPLETED
    ) {
      return this.sessionResults;
    }

    this.setState(SESSION_STATES.COMPLETING);
    this.isSubmitting = true;

    const now = performance.now();
    if (this.lastResumeTime !== null) {
      this.activeDurationMs += now - this.lastResumeTime;
      this.lastResumeTime = null;
    }
    this.endTime = now;

    // 2. Compute effective completed sets cleanly from actual reps/sets
    const activeSetCompleted =
      this.completedRepsInSet > 0 && this.completedSets < this.currentSet
        ? Math.min(this.config.targetSets, this.currentSet)
        : this.completedSets;
    const effectiveSetsCompleted =
      activeSetCompleted > 0
        ? activeSetCompleted
        : this.completedReps > 0
        ? Math.min(this.currentSet, this.config.targetSets)
        : 0;

    // 3. Build structured session results without fabricated defaults
    const results = this.buildSessionResults(SESSION_STATES.COMPLETED);
    results.completed_sets = effectiveSetsCompleted;
    this.sessionResults = results;

    // 4. Persist to backend database ONLY when actual movement/repetitions were measured
    const loggerFn = options.customLogger || logSession;
    const isAuthenticated = options.isAuthenticated ?? true;
    const payload = {
      exercise_id: this.config.exerciseId || this.config.exerciseSlug,
      exercise_slug: this.config.exerciseSlug || this.config.exerciseId,
      exercise_name: this.config.exerciseName,
      assignment_id: this.config.assignmentId || null,
      sets_completed: effectiveSetsCompleted,
      reps_completed: this.completedReps,
      duration_seconds: results.duration_sec,
      average_form_accuracy_pct: this.movementScore > 0 ? this.movementScore : null,
      peak_angle_degrees: this.peakAngle > 0 ? Math.round(this.peakAngle * 10) / 10 : null,
      compensation_flags: Array.from(this.compensationFlags),
      client_session_id: this.clientSessionId,
      notes: results.key_feedback.slice(0, 2).join('. ') || null,
    };

    try {
      if (!this.hasMeasuredMovement()) {
        results.persisted = false;
        results.not_persisted_reason = 'no_movement_detected';
      } else if (isAuthenticated && typeof loggerFn === 'function') {
        const response = await loggerFn(payload);
        results.persisted = true;
        results.persisted_record_id = response?.id || 'persisted';
      }
    } catch (err) {
      console.warn('Session persistence error (offline queue fallback):', err.message);
      results.persisted = false;
      results.is_offline = true;
      results.persistence_error = err.message;
      queueOfflineSession(payload, results);
    } finally {
      this.isSubmitting = false;
      this.setState(SESSION_STATES.COMPLETED);
      if (this.config.onResultsReady) {
        this.config.onResultsReady(results);
      }
    }

    return results;
  }

  /**
   * Live telemetry ingestion from Phases 8–13.
   */
  updateTelemetry(telemetry = {}) {
    if (this.status !== SESSION_STATES.ACTIVE && this.status !== SESSION_STATES.STARTING) {
      return;
    }

    if (typeof telemetry.repCount === 'number' && telemetry.repCount >= 0) {
      if (typeof telemetry.totalRepCount === 'number') {
        this.completedReps = telemetry.totalRepCount;
        this.completedRepsInSet = telemetry.repCount;
      } else {
        this.completedReps = telemetry.repCount;
        this.completedRepsInSet = telemetry.repCount;
      }
    }

    if (typeof telemetry.activeAngle === 'number' && telemetry.activeAngle > 0) {
      this.peakAngle = Math.max(this.peakAngle, telemetry.activeAngle);
    }

    if (telemetry.qualityData) {
      this.qualityTelemetry = telemetry.qualityData;
      if (typeof telemetry.qualityData.score === 'number' && telemetry.qualityData.score > 0) {
        if (typeof telemetry.qualityData.rep_number === 'number') {
          const repKey = `${this.currentSet}:${telemetry.qualityData.rep_number}`;
          if (repKey !== this.lastScoredRepKey) {
            this.lastScoredRepKey = repKey;
            this.measuredRepScores.push(telemetry.qualityData.score);
          }
          const sum = this.measuredRepScores.reduce((acc, val) => acc + val, 0);
          this.movementScore = Math.round((sum / this.measuredRepScores.length) * 10) / 10;
        } else if (this.measuredRepScores.length === 0) {
          this.movementScore = telemetry.qualityData.score;
        }
      }
    }

    if (
      this.measuredRepScores.length === 0 &&
      telemetry.sessionQuality &&
      typeof telemetry.sessionQuality.score === 'number' &&
      telemetry.sessionQuality.score > 0
    ) {
      this.movementScore = telemetry.sessionQuality.score;
    }

    if (telemetry.feedbackData?.message) {
      this.feedbackEvents.add(telemetry.feedbackData.message);
    }

    if (telemetry.postureAlert) {
      this.compensationFlags.add(telemetry.postureAlert);
    }
  }

  getActiveDurationSec(now = performance.now()) {
    let totalMs = this.activeDurationMs;
    if (this.status === SESSION_STATES.ACTIVE && this.lastResumeTime !== null) {
      totalMs += now - this.lastResumeTime;
    }
    return Math.max(0, Math.round(totalMs / 1000));
  }

  formatDuration(seconds) {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  }

  buildSessionResults(completionStatus = SESSION_STATES.COMPLETED) {
    const durationSec = this.getActiveDurationSec();
    const formattedDuration = this.formatDuration(durationSec);
    const feedbackList = Array.from(this.feedbackEvents);
    const measured = this.hasMeasuredMovement();

    const defaultFeedback = !measured
      ? 'No repetitions or tracked movement were recorded during this session.'
      : completionStatus === SESSION_STATES.COMPLETED
      ? 'Session movement telemetry recorded.'
      : 'Session exited early. Rest and resume when ready.';

    return {
      exercise_name: this.config.exerciseName,
      exercise_id: this.config.exerciseId,
      exercise_slug: this.config.exerciseSlug || this.config.exerciseId,
      completed_reps: this.completedReps,
      target_reps: this.config.targetReps,
      total_target_reps: (this.config.targetReps || 0) * Math.max(1, this.config.targetSets || 1),
      completed_sets: this.completedSets,
      target_sets: this.config.targetSets,
      duration: formattedDuration,
      duration_sec: durationSec,
      movement_score: this.movementScore > 0 ? this.movementScore : null,
      peak_angle_degrees: this.peakAngle > 0 ? Math.round(this.peakAngle * 10) / 10 : null,
      metrics_availability: {
        repetitions: this.completedReps > 0 ? 'measured' : 'none',
        duration: durationSec > 0 ? 'measured' : 'none',
        peak_angle: this.peakAngle > 0 ? 'measured' : 'unavailable',
        movement_score: this.movementScore > 0 ? 'measured' : 'unavailable',
      },
      key_feedback: feedbackList.length > 0 ? feedbackList.slice(0, 4) : [defaultFeedback],
      completion_status: completionStatus,
      no_movement_detected: !measured,
      timestamp: new Date().toISOString(),
      disclaimer:
        'Application-defined exercise performance metric. Not a medical diagnosis or clinical recovery score.',
    };
  }

  reset() {
    this.status = SESSION_STATES.READY;
    this.errorMessage = null;
    this.clientSessionId = generateClientSessionId();
    this.startTime = null;
    this.endTime = null;
    this.activeDurationMs = 0;
    this.lastResumeTime = null;
    this.currentSet = 1;
    this.completedSets = 0;
    this.completedRepsInSet = 0;
    this.completedReps = 0;
    this.peakAngle = 0;
    this.movementScore = 0;
    this.measuredRepScores = [];
    this.lastScoredRepKey = null;
    this.qualityTelemetry = null;
    this.feedbackEvents.clear();
    this.compensationFlags.clear();
    this.sessionResults = null;
    this.isSubmitting = false;
  }
}

export function createSessionController(config = {}) {
  return new SessionController(config);
}

const OFFLINE_SESSIONS_KEY = 'offline_sessions';

function readOfflineQueue() {
  if (typeof localStorage === 'undefined') return [];
  try {
    const raw = JSON.parse(localStorage.getItem(OFFLINE_SESSIONS_KEY) || '[]');
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function notifyQueueChanged() {
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
    window.dispatchEvent(new CustomEvent('rehab:offline-queue-changed'));
  }
}

function writeOfflineQueue(items) {
  if (typeof localStorage === 'undefined') return;
  try {
    if (!items || items.length === 0) {
      localStorage.removeItem(OFFLINE_SESSIONS_KEY);
    } else {
      localStorage.setItem(OFFLINE_SESSIONS_KEY, JSON.stringify(items));
    }
    notifyQueueChanged();
  } catch {
    // Safe no-op on blocked storage
  }
}

export function getPendingOfflineSessionsCount() {
  return readOfflineQueue().length;
}

export function queueOfflineSession(payload, summary = null) {
  if (!payload || !payload.client_session_id) return false;
  const queue = readOfflineQueue();
  const alreadyQueued = queue.some(
    (item) => (item?.client_session_id || item?.payload?.client_session_id) === payload.client_session_id
  );
  if (alreadyQueued) return false;
  queue.push({
    client_session_id: payload.client_session_id,
    payload,
    summary,
    queued_at: new Date().toISOString(),
  });
  writeOfflineQueue(queue);
  return true;
}

function buildPayloadFromQueueItem(item) {
  if (item?.payload && item.payload.exercise_id) {
    return item.payload;
  }
  if (item && (item.exercise_id || item.exercise_slug) && (item.completed_reps > 0 || item.movement_score > 0 || item.peak_angle_degrees > 0)) {
    return {
      exercise_id: item.exercise_id || item.exercise_slug,
      exercise_slug: item.exercise_slug || item.exercise_id,
      exercise_name: item.exercise_name || 'Rehabilitation Exercise',
      assignment_id: item.assignment_id || null,
      sets_completed: Number(item.completed_sets || 0),
      reps_completed: Number(item.completed_reps || 0),
      duration_seconds: Number(item.duration_sec || 0),
      average_form_accuracy_pct: typeof item.movement_score === 'number' && item.movement_score > 0 ? item.movement_score : null,
      peak_angle_degrees: typeof item.peak_angle_degrees === 'number' && item.peak_angle_degrees > 0 ? item.peak_angle_degrees : null,
      compensation_flags: Array.isArray(item.compensation_flags) ? item.compensation_flags : [],
      client_session_id: item.client_session_id || item.timestamp || null,
      notes: Array.isArray(item.key_feedback) ? item.key_feedback.slice(0, 2).join('. ') : null,
    };
  }
  return null;
}

let activeSyncPromise = null;

async function executeOfflineSync(isAuthenticated, loggerFn) {
  const queueSnapshot = readOfflineQueue();
  if (!isAuthenticated || typeof loggerFn !== 'function' || queueSnapshot.length === 0) {
    return { syncedCount: 0, remainingCount: queueSnapshot.length, syncedIds: [] };
  }

  const completedClientIds = new Set();
  const syncedIds = [];

  for (const item of queueSnapshot) {
    const payload = buildPayloadFromQueueItem(item);
    const clientKey = item?.client_session_id || item?.payload?.client_session_id || item?.timestamp;
    if (!payload) {
      if (clientKey) completedClientIds.add(clientKey);
      continue;
    }

    try {
      const saved = await loggerFn(payload);
      syncedIds.push(saved?.id || payload.client_session_id || 'synced');
      if (clientKey) completedClientIds.add(clientKey);
    } catch (err) {
      const status = err?.status;
      const isPermanentValidationError =
        status === 400 || status === 404 || status === 422;
      if (isPermanentValidationError && clientKey) {
        completedClientIds.add(clientKey);
      }
      // Keep items on network errors, 401/403 auth issues, or 5xx outages
    }
  }

  // Remove only completed items from the latest live queue so concurrently queued sessions are never dropped
  const latestQueue = readOfflineQueue();
  const nextRemaining = latestQueue.filter((item) => {
    const key = item?.client_session_id || item?.payload?.client_session_id || item?.timestamp;
    return !key || !completedClientIds.has(key);
  });
  writeOfflineQueue(nextRemaining);

  return {
    syncedCount: syncedIds.length,
    remainingCount: nextRemaining.length,
    syncedIds,
  };
}

export async function syncOfflineSessions(options = {}) {
  const isAuthenticated =
    options.isAuthenticated ??
    (typeof localStorage !== 'undefined' && Boolean(localStorage.getItem('rehab_token')));
  const loggerFn = options.customLogger || logSession;

  if (options.customLogger) {
    return executeOfflineSync(isAuthenticated, loggerFn);
  }

  if (activeSyncPromise) {
    return activeSyncPromise;
  }

  activeSyncPromise = executeOfflineSync(isAuthenticated, loggerFn).finally(() => {
    activeSyncPromise = null;
  });
  return activeSyncPromise;
}

/**
 * API client for the AI Rehabilitation Coach backend.
 *
 * All functions return parsed JSON or throw an Error with a user-friendly
 * message extracted from the server's response body.
 */

export function resolveApiBaseUrl() {
  const configured =
    typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_API_BASE_URL
      ? String(import.meta.env.VITE_API_BASE_URL).trim()
      : '';
  if (configured) {
    return configured.replace(/\/+$/, '');
  }
  const isProdBuild = Boolean(
    typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.PROD
  );
  if (
    isProdBuild &&
    typeof window !== 'undefined' &&
    window.location &&
    window.location.hostname &&
    window.location.hostname !== 'localhost' &&
    window.location.hostname !== '127.0.0.1'
  ) {
    return `${window.location.origin}/api/v1`;
  }
  return 'http://127.0.0.1:8000/api/v1';
}

const BASE_URL = resolveApiBaseUrl();

// ---------------------------------------------------------------------------
// Core fetch wrapper
// ---------------------------------------------------------------------------

/**
 * Sends an HTTP request to the backend, automatically attaching the JWT
 * from localStorage as a Bearer token when available.
 *
 * @param {string} path   - Endpoint path relative to BASE_URL (e.g. '/auth/login')
 * @param {RequestInit} options - Fetch options (method, body, headers, …)
 * @returns {Promise<any>} Parsed JSON response body
 * @throws {Error} with a descriptive message on non-2xx or network responses
 */
async function apiFetch(path, options = {}) {
  const token = typeof localStorage !== 'undefined' ? localStorage.getItem('rehab_token') : null;
  const timeoutMs = typeof options.timeoutMs === 'number' ? options.timeoutMs : 15000;
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timerId = controller && timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : null;

  const headers = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers ?? {}),
  };

  let response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      ...options,
      headers,
      signal: options.signal ?? controller?.signal,
    });
  } catch (networkErr) {
    const isTimeout = networkErr?.name === 'AbortError';
    const err = new Error(
      isTimeout
        ? `Request timed out after ${Math.round(timeoutMs / 1000)}s while connecting to ${BASE_URL}.`
        : `Unable to reach the backend server at ${BASE_URL}. Ensure the FastAPI server is running and CORS allows this origin.`
    );
    err.isNetworkError = true;
    err.isTimeout = isTimeout;
    err.cause = networkErr;
    throw err;
  } finally {
    if (timerId) clearTimeout(timerId);
  }

  // Parse body regardless of status — the server normally returns JSON
  let body = null;
  if (response.status !== 204) {
    try {
      body = await response.json();
    } catch {
      body = null;
    }
  }

  if (!response.ok) {
    if (response.status === 401 && path !== '/auth/login' && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('auth:unauthorized'));
    }
    // FastAPI returns { "detail": "..." } or { "message": "...", "details": [...] } for errors
    const validationDetail =
      body &&
      body.message === 'Request validation failed' &&
      Array.isArray(body.details) &&
      body.details[0]?.msg
        ? body.details[0].msg
        : null;
    const message =
      validationDetail ||
      (body && (body.detail || body.message)) ||
      `Request failed with status ${response.status}`;
    const err = new Error(message);
    err.status = response.status;
    throw err;
  }

  return body;
}

async function apiFetchBlob(path, timeoutMs = 35000) {
  const token = typeof localStorage !== 'undefined' ? localStorage.getItem('rehab_token') : null;
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timerId = controller && timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : null;

  let response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      headers,
      signal: controller?.signal,
    });
  } catch (networkErr) {
    const isTimeout = networkErr?.name === 'AbortError';
    const err = new Error(
      isTimeout
        ? `File download timed out after ${Math.round(timeoutMs / 1000)}s while connecting to ${BASE_URL}.`
        : `Unable to reach the backend server at ${BASE_URL}. Ensure the FastAPI server is running and CORS allows this origin.`
    );
    err.isNetworkError = true;
    err.isTimeout = isTimeout;
    err.cause = networkErr;
    throw err;
  } finally {
    if (timerId) clearTimeout(timerId);
  }

  if (!response.ok) {
    if (response.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('auth:unauthorized'));
    }
    let detail = `Download failed with status ${response.status}`;
    try {
      const errBody = await response.json();
      if (errBody?.detail || errBody?.message) detail = errBody.detail || errBody.message;
    } catch {
      // ignore non-JSON error body
    }
    const err = new Error(detail);
    err.status = response.status;
    throw err;
  }

  return response.blob();
}

export function triggerBrowserFileDownload(blob, filename) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => window.URL.revokeObjectURL(url), 1000);
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

/**
 * Authenticate with email + password and receive a JWT token.
 * @returns {{ access_token: string, token_type: string, user: object }}
 */
export async function login(email, password) {
  return apiFetch('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
}

/**
 * Register a new patient user account (pending clinical approval).
 * @param {string} full_name
 * @param {string} email
 * @param {string} password
 * @param {string|object} [roleOrOptions='patient']
 * @param {object} [extraOptions={}]
 * @returns {Promise<{ message: string, requires_approval?: boolean, user: object }>}
 */
export async function register(full_name, email, password, roleOrOptions = 'patient', extraOptions = {}) {
  const opts =
    typeof roleOrOptions === 'object' && roleOrOptions !== null
      ? roleOrOptions
      : { role: roleOrOptions || 'patient', ...(extraOptions || {}) };
  const payload = {
    full_name,
    email,
    password,
    role: opts.role || 'patient',
  };
  if (opts.injury_condition && String(opts.injury_condition).trim()) {
    payload.injury_condition = String(opts.injury_condition).trim();
  }
  if (opts.referral_code && String(opts.referral_code).trim()) {
    payload.referral_code = String(opts.referral_code).trim().toUpperCase();
  }
  return apiFetch('/auth/register', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Fetch the profile of the currently authenticated user.
 * @returns {object} UserResponse
 */
export async function getMe() {
  return apiFetch('/auth/me');
}

// ---------------------------------------------------------------------------
// Exercises
// ---------------------------------------------------------------------------

/**
 * List active exercises, optionally filtered by category key.
 * @param {string|null} category - e.g. 'knee', 'shoulder', 'spine'
 * @returns {{ exercises: object[], total: number, category: string|null }}
 */
export async function getExercises(category = null) {
  const query = category ? `?category=${encodeURIComponent(category)}` : '';
  return apiFetch(`/exercises${query}`);
}

/**
 * Fetch a single exercise by its URL slug.
 * @param {string} slug
 * @returns {object} ExerciseResponse
 */
export async function getExerciseBySlug(slug) {
  return apiFetch(`/exercises/${encodeURIComponent(slug)}`);
}

// ---------------------------------------------------------------------------
// Sessions
// ---------------------------------------------------------------------------

/**
 * Log a completed rehabilitation session.
 * @param {{ exercise_id, exercise_name, sets_completed, reps_completed,
 *            average_form_accuracy_pct, peak_angle_degrees?, notes? }} payload
 * @returns {object} SessionResponse
 */
export async function logSession(payload) {
  return apiFetch('/sessions', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Retrieve the current patient's session history.
 * @returns {object[]} Array of SessionResponse
 */
export async function getMySessions() {
  return apiFetch('/sessions/me');
}

// ---------------------------------------------------------------------------
// Progress
// ---------------------------------------------------------------------------

/**
 * Retrieve the current patient's aggregated recovery progress summary.
 * (Phase 14 — preserved for backwards compatibility)
 * @returns {object} ProgressSummaryResponse
 */
export async function getMyProgress() {
  return apiFetch('/progress/me');
}

/**
 * Retrieve the full analytics summary including trend data and exercise breakdown.
 * (Phase 15)
 * @returns {object} DetailedProgressResponse
 */
export async function getMyAnalytics(period = 'all') {
  const params = new URLSearchParams();
  if (period) params.set('period', period);
  const qs = params.toString() ? `?${params.toString()}` : '';
  return apiFetch(`/progress/analytics${qs}`);
}

/**
 * Retrieve paginated session history with optional exercise filter.
 * (Phase 15)
 * @param {{ page?: number, pageSize?: number, exercise?: string }} opts
 * @returns {object} SessionHistoryResponse
 */
export async function getMyHistory({ page = 1, pageSize = 20, exercise = null } = {}) {
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (exercise) params.set('exercise', exercise);
  return apiFetch(`/progress/history?${params.toString()}`);
}

/**
 * Retrieve per-exercise performance breakdown.
 * (Phase 15)
 * @param {string|null} exercise - Optional exercise name filter
 * @param {string} [period='all']
 * @returns {object[]} ExerciseAnalyticsSummary[]
 */
export async function getMyExerciseProgress(exercise = null, period = 'all') {
  const params = new URLSearchParams();
  if (exercise) params.set('exercise', exercise);
  if (period) params.set('period', period);
  const query = params.toString() ? `?${params.toString()}` : '';
  return apiFetch(`/progress/exercises${query}`);
}

/**
 * Download the authenticated patient's PDF rehabilitation progress report.
 * @param {'daily'|'weekly'|'monthly'} [period='weekly']
 */
export async function downloadMyProgressPdf(period = 'weekly') {
  const blob = await apiFetchBlob(`/progress/report/pdf?period=${encodeURIComponent(period)}`);
  triggerBrowserFileDownload(blob, `rehab-progress-report-${period}.pdf`);
  return blob;
}

// ---------------------------------------------------------------------------
// Phase 16: Clinician Portal & Exercise Prescriptions
// ---------------------------------------------------------------------------

/**
 * Retrieve clinician dashboard summary metrics and assigned patient roster.
 * @returns {Promise<object>} ClinicianDashboardResponse
 */
export async function getClinicianDashboard() {
  return apiFetch('/therapist/dashboard');
}

/**
 * Retrieve the authenticated clinician's assigned patient roster.
 * @returns {Promise<object>} PatientRosterResponse
 */
export async function getClinicianPatientRoster() {
  return apiFetch('/therapist/patients');
}

/**
 * Retrieve detailed profile, progress charts, session history, prescriptions,
 * and clinical notes for a specific assigned patient.
 * @param {string} patientId
 * @returns {Promise<object>} PatientDetailProgressResponse
 */
export async function getTherapistAnalytics(period = 'weekly') {
  return apiFetch(`/therapist/analytics?period=${encodeURIComponent(period)}`);
}

/**
 * Retrieve detailed profile, progress charts, session history, prescriptions,
 * and clinical notes for a specific assigned patient.
 * @param {string} patientId
 * @param {string} [period='all']
 * @returns {Promise<object>} PatientDetailProgressResponse
 */
export async function getTherapistPatientProgress(patientId, period = 'all') {
  const query = period ? `?period=${encodeURIComponent(period)}` : '';
  return apiFetch(`/therapist/patients/${encodeURIComponent(patientId)}/progress${query}`);
}

/**
 * Download a PDF progress report for an assigned patient (physiotherapist only).
 * @param {string} patientId
 * @param {'daily'|'weekly'|'monthly'} [period='weekly']
 */
export async function downloadPatientProgressPdf(patientId, period = 'weekly') {
  const blob = await apiFetchBlob(
    `/therapist/patients/${encodeURIComponent(patientId)}/report/pdf?period=${encodeURIComponent(period)}`
  );
  triggerBrowserFileDownload(blob, `patient-${patientId}-progress-${period}.pdf`);
  return blob;
}

/**
 * Save a physiotherapist clinical note on an assigned patient profile
 * and optionally send a clinical_feedback notification.
 * @param {string} patientId
 * @param {{ note: string, send_notification?: boolean }} payload
 * @returns {Promise<object>} PatientClinicalNoteResponse
 */
export async function saveTherapistPatientNote(patientId, payload) {
  return apiFetch(`/therapist/patients/${encodeURIComponent(patientId)}/notes`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Prescribe a new rehabilitation exercise routine to an assigned patient.
 * @param {object} payload - AssignmentCreateRequest
 * @returns {Promise<object>} AssignmentResponse
 */
export async function createPrescription(payload) {
  return apiFetch('/assignments', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Retrieve all exercise prescriptions assigned to a specific patient.
 * @param {string} patientId
 * @returns {Promise<object>} AssignmentListResponse
 */
export async function getPatientPrescriptions(patientId) {
  return apiFetch(`/assignments/patient/${encodeURIComponent(patientId)}`);
}

/**
 * Retrieve a single exercise prescription by ID.
 * @param {string} assignmentId
 * @returns {Promise<object>} AssignmentResponse
 */
export async function getPrescription(assignmentId) {
  return apiFetch(`/assignments/${encodeURIComponent(assignmentId)}`);
}

/**
 * Update parameters on an existing prescription.
 * @param {string} assignmentId
 * @param {object} payload - AssignmentUpdateRequest
 * @returns {Promise<object>} AssignmentResponse
 */
export async function updatePrescription(assignmentId, payload) {
  return apiFetch(`/assignments/${encodeURIComponent(assignmentId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

/**
 * Deactivate (mark completed) an exercise prescription.
 * @param {string} assignmentId
 * @returns {Promise<object>} AssignmentResponse
 */
export async function deactivatePrescription(assignmentId) {
  return apiFetch(`/assignments/${encodeURIComponent(assignmentId)}`, {
    method: 'DELETE',
  });
}

// ---------------------------------------------------------------------------
// Phase 17 — Patient Prescribed Routine
// ---------------------------------------------------------------------------

/**
 * Retrieve the authenticated patient's own active exercise prescriptions.
 * Scoped strictly to the JWT-authenticated user — no patient_id accepted from client.
 * @returns {Promise<object>} AssignmentListResponse { assignments: [], total: number }
 */
export async function getMyPrescriptions() {
  return apiFetch('/assignments/my-routine');
}

// ---------------------------------------------------------------------------
// Phase 17 & Phase 24 — Unified Notifications & Preferences
// ---------------------------------------------------------------------------

/**
 * Retrieve notifications for the authenticated user (Admin, Physiotherapist, or Patient).
 * @param {{ category?: string, unreadOnly?: boolean, limit?: number, offset?: number }} [opts]
 * @returns {Promise<object>} NotificationListResponse { notifications: [], unread_count, total, total_all, category_unread_counts }
 */
export async function getNotifications(opts = {}) {
  const params = new URLSearchParams();
  if (opts?.category && opts.category !== 'all') {
    params.set('category', opts.category);
  }
  if (opts?.unreadOnly) {
    params.set('unread_only', 'true');
  }
  if (typeof opts?.limit === 'number') {
    params.set('limit', String(opts.limit));
  }
  if (typeof opts?.offset === 'number' && opts.offset > 0) {
    params.set('offset', String(opts.offset));
  }
  const qs = params.toString();
  return apiFetch(qs ? `/notifications?${qs}` : '/notifications');
}

/**
 * Retrieve lightweight unread notification count for polling.
 * @returns {Promise<{ unread_count: number }>}
 */
export async function getUnreadNotificationCount() {
  return apiFetch('/notifications/unread-count');
}

/**
 * Mark a specific notification as read.
 * @param {string} notificationId
 * @returns {Promise<object>} NotificationMarkReadResponse { id, is_read, message }
 */
export async function markNotificationRead(notificationId) {
  return apiFetch(`/notifications/${encodeURIComponent(notificationId)}/read`, {
    method: 'PATCH',
  });
}

/**
 * Mark all unread notifications (optionally within a category) as read.
 * @param {string|null} [category=null]
 * @returns {Promise<{ updated_count: number, unread_count: number, message: string }>}
 */
export async function markAllNotificationsRead(category = null) {
  const qs = category && category !== 'all' ? `?category=${encodeURIComponent(category)}` : '';
  return apiFetch(`/notifications/read-all${qs}`, {
    method: 'PATCH',
  });
}

/**
 * Retrieve user notification category preferences.
 * @returns {Promise<{ appointments: boolean, billing: boolean, rehabilitation: boolean, progress: boolean, updated_at: string|null }>}
 */
export async function getNotificationPreferences() {
  return apiFetch('/notifications/preferences');
}

/**
 * Update user notification category preferences.
 * @param {{ appointments?: boolean, billing?: boolean, rehabilitation?: boolean, progress?: boolean }} payload
 * @returns {Promise<object>}
 */
export async function updateNotificationPreferences(payload) {
  return apiFetch('/notifications/preferences', {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Step 2 — Administrator Portal
// ---------------------------------------------------------------------------

/**
 * Retrieve clinic-wide overview counts and recent activity.
 * @returns {Promise<object>} AdminOverviewResponse
 */
export async function getAdminOverview() {
  return apiFetch('/admin/overview');
}

/**
 * Retrieve clinic-wide rehabilitation analytics across a reporting period.
 * @param {'daily'|'weekly'|'monthly'} [period='weekly']
 * @returns {Promise<object>} AdminAnalyticsResponse
 */
export async function getAdminAnalytics(period = 'weekly') {
  return apiFetch(`/admin/analytics?period=${encodeURIComponent(period)}`);
}

/**
 * Retrieve recent clinic and user activity records.
 * @param {number} [limit=20]
 * @returns {Promise<object>} AdminActivityResponse
 */
export async function getAdminActivity(limit = 20) {
  return apiFetch(`/admin/activity?limit=${encodeURIComponent(String(limit))}`);
}

/**
 * List users with pagination and filtering.
 * @param {{ page?: number, pageSize?: number, role?: string|null, isActive?: boolean|null, search?: string|null }} opts
 * @returns {Promise<object>} AdminUserListResponse
 */
export async function getAdminUsers({
  page = 1,
  pageSize = 20,
  role = null,
  isActive = null,
  search = null,
} = {}) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (role) params.set('role', role);
  if (typeof isActive === 'boolean') params.set('is_active', String(isActive));
  if (search && search.trim()) params.set('search', search.trim());
  return apiFetch(`/admin/users?${params.toString()}`);
}

/**
 * Provision a new user account (patient, physiotherapist, therapist, or admin).
 * Uses the admin-protected /auth/admin/users endpoint.
 * @param {{ full_name: string, email: string, password: string, role: string }} payload
 * @returns {Promise<object>} RegisterResponse
 */
export async function createAdminUser(payload) {
  return apiFetch('/auth/admin/users', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Safely update permitted user details or account status.
 * @param {string} userId
 * @param {{ full_name?: string, is_active?: boolean, status?: string }} payload
 * @returns {Promise<object>} UserResponse
 */
export async function updateAdminUser(userId, payload) {
  return apiFetch(`/admin/users/${encodeURIComponent(userId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

/**
 * List patient accounts and profiles.
 * @param {string|null} [search=null]
 * @returns {Promise<object>} AdminPatientListResponse
 */
export async function getAdminPatients(search = null) {
  const query = search && search.trim() ? `?search=${encodeURIComponent(search.trim())}` : '';
  return apiFetch(`/admin/patients${query}`);
}

/**
 * List physiotherapist and therapist accounts.
 * @param {string|null} [search=null]
 * @returns {Promise<object>} AdminTherapistListResponse
 */
export async function getAdminTherapists(search = null) {
  const query = search && search.trim() ? `?search=${encodeURIComponent(search.trim())}` : '';
  return apiFetch(`/admin/therapists${query}`);
}

/**
 * Assign a patient to a valid active physiotherapist/therapist.
 * @param {string} patientId
 * @param {{ therapist_user_id: string, injury_condition?: string, protocol_stage?: string }} payload
 * @returns {Promise<object>} AdminPatientItem
 */
export async function assignPatientToTherapist(patientId, payload) {
  return apiFetch(`/admin/patients/${encodeURIComponent(patientId)}/assign`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

/**
 * Update permitted patient account and clinical profile fields (admin only).
 * @param {string} patientId
 * @param {object} payload
 * @returns {Promise<object>} AdminPatientItem
 */
export async function updateAdminPatient(patientId, payload) {
  return apiFetch(`/admin/patients/${encodeURIComponent(patientId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

/**
 * Update permitted clinician account and profile fields (admin only).
 * @param {string} therapistId
 * @param {object} payload
 * @returns {Promise<object>} AdminTherapistItem
 */
export async function updateAdminTherapist(therapistId, payload) {
  return apiFetch(`/admin/therapists/${encodeURIComponent(therapistId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Stage 3 — Patient Registration Approval Queue (Admin & Physiotherapist)
// ---------------------------------------------------------------------------

/**
 * List patient registrations clinic-wide for Admin triage.
 * @param {{ statusFilter?: string, unassignedOnly?: boolean, search?: string|null }} [opts]
 * @returns {Promise<{ registrations: object[], total: number }>}
 */
export async function getAdminRegistrations({
  statusFilter = 'pending',
  unassignedOnly = false,
  search = null,
} = {}) {
  const params = new URLSearchParams();
  if (statusFilter) params.set('status_filter', statusFilter);
  if (unassignedOnly) params.set('unassigned_only', 'true');
  if (search && search.trim()) params.set('search', search.trim());
  const qs = params.toString();
  return apiFetch(qs ? `/admin/registrations?${qs}` : '/admin/registrations');
}

/**
 * Approve a pending patient registration (Admin).
 * @param {string} patientId
 * @param {{ therapist_user_id?: string }|null} [payload=null]
 * @returns {Promise<{ message: string, registration: object }>}
 */
export async function approveAdminRegistration(patientId, payload = null) {
  return apiFetch(`/admin/registrations/${encodeURIComponent(patientId)}/approve`, {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  });
}

/**
 * Reject a pending patient registration (Admin).
 * @param {string} patientId
 * @param {string|null} [reason=null]
 * @returns {Promise<{ message: string, registration: object }>}
 */
export async function rejectAdminRegistration(patientId, reason = null) {
  return apiFetch(`/admin/registrations/${encodeURIComponent(patientId)}/reject`, {
    method: 'POST',
    body: JSON.stringify(reason && reason.trim() ? { reason: reason.trim() } : {}),
  });
}

/**
 * List scoped patient registrations for the authenticated physiotherapist.
 * @param {{ statusFilter?: string, search?: string|null }} [opts]
 * @returns {Promise<{ registrations: object[], total: number, referral_code?: string|null }>}
 */
export async function getTherapistRegistrations({
  statusFilter = 'pending',
  search = null,
} = {}) {
  const params = new URLSearchParams();
  if (statusFilter) params.set('status_filter', statusFilter);
  if (search && search.trim()) params.set('search', search.trim());
  const qs = params.toString();
  return apiFetch(qs ? `/therapist/registrations?${qs}` : '/therapist/registrations');
}

/**
 * Approve an authorized pending patient registration (Physiotherapist).
 * @param {string} patientId
 * @returns {Promise<{ message: string, registration: object }>}
 */
export async function approveTherapistRegistration(patientId) {
  return apiFetch(`/therapist/registrations/${encodeURIComponent(patientId)}/approve`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

/**
 * Reject an authorized pending patient registration (Physiotherapist).
 * @param {string} patientId
 * @param {string|null} [reason=null]
 * @returns {Promise<{ message: string, registration: object }>}
 */
export async function rejectTherapistRegistration(patientId, reason = null) {
  return apiFetch(`/therapist/registrations/${encodeURIComponent(patientId)}/reject`, {
    method: 'POST',
    body: JSON.stringify(reason && reason.trim() ? { reason: reason.trim() } : {}),
  });
}

/**
 * Monitor stored clinic rehabilitation sessions (admin only).
 * @param {{ patientId?: string|null, exerciseSlug?: string|null, statusFilter?: string|null, limit?: number }} opts
 * @returns {Promise<object>} AdminSessionListResponse
 */
export async function getAdminSessions({
  patientId = null,
  exerciseSlug = null,
  statusFilter = null,
  limit = 50,
} = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (patientId) params.set('patient_id', patientId);
  if (exerciseSlug) params.set('exercise_slug', exerciseSlug);
  if (statusFilter) params.set('status_filter', statusFilter);
  return apiFetch(`/admin/sessions?${params.toString()}`);
}

/**
 * List the full exercise catalogue including active & inactive exercises (admin only).
 * @returns {Promise<object>} AdminExerciseListResponse
 */
export async function getAdminExercises() {
  return apiFetch('/admin/exercises');
}

/**
 * Create a new exercise in the global MongoDB exercise catalogue (admin only).
 * @param {object} payload
 * @returns {Promise<object>} ExerciseResponse
 */
export async function createAdminExercise(payload) {
  return apiFetch('/admin/exercises', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Update metadata/parameters of an existing exercise without altering its slug (admin only).
 * @param {string} exerciseId
 * @param {object} payload
 * @returns {Promise<object>} ExerciseResponse
 */
export async function updateAdminExercise(exerciseId, payload) {
  return apiFetch(`/admin/exercises/${encodeURIComponent(exerciseId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

/**
 * Activate or deactivate an exercise in the global catalogue (admin only).
 * Historical prescriptions and sessions remain intact.
 * @param {string} exerciseId
 * @param {boolean} isActive
 * @returns {Promise<object>} ExerciseResponse
 */
export async function updateAdminExerciseStatus(exerciseId, isActive) {
  return apiFetch(`/admin/exercises/${encodeURIComponent(exerciseId)}/status`, {
    method: 'PATCH',
    body: JSON.stringify({ is_active: Boolean(isActive) }),
  });
}

// ── Appointment Scheduling & Calendar Management (Phase 20) ──────────────────

/**
 * List clinic (admin) or clinician-scoped (physiotherapist) appointments plus stats.
 * @param {object} opts
 * @returns {Promise<object>} AppointmentListResponse
 */
export async function getAppointments({
  search = null,
  statusFilter = null,
  dateFilter = null,
  dateFrom = null,
  dateTo = null,
  patientId = null,
  therapistUserId = null,
} = {}) {
  const params = new URLSearchParams();
  if (search && search.trim()) params.set('search', search.trim());
  if (statusFilter && statusFilter !== 'all') params.set('status_filter', statusFilter);
  if (dateFilter) params.set('date_filter', dateFilter);
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  if (patientId) params.set('patient_id', patientId);
  if (therapistUserId) params.set('therapist_user_id', therapistUserId);
  const qs = params.toString();
  return apiFetch(`/appointments${qs ? `?${qs}` : ''}`);
}

/**
 * Retrieve upcoming and historical appointments for the authenticated patient (read-only).
 * @returns {Promise<object>} PatientAppointmentListResponse
 */
export async function getMyAppointments() {
  return apiFetch('/appointments/my');
}

/**
 * Retrieve role-scoped appointment statistics.
 * @returns {Promise<object>} AppointmentStatsResponse
 */
export async function getAppointmentStats() {
  return apiFetch('/appointments/stats');
}

/**
 * Retrieve single appointment details.
 * @param {string} appointmentId
 * @returns {Promise<object>}
 */
export async function getAppointmentById(appointmentId) {
  return apiFetch(`/appointments/${encodeURIComponent(appointmentId)}`);
}

/**
 * Schedule a new appointment with overlap conflict validation.
 * @param {object} payload
 * @returns {Promise<object>} AppointmentResponse
 */
export async function createAppointment(payload) {
  return apiFetch('/appointments', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Update permitted appointment details (Admin or owning Physiotherapist).
 * @param {string} appointmentId
 * @param {object} payload
 * @returns {Promise<object>} AppointmentResponse
 */
export async function updateAppointment(appointmentId, payload) {
  return apiFetch(`/appointments/${encodeURIComponent(appointmentId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

/**
 * Reschedule an appointment to a new date/time window.
 * @param {string} appointmentId
 * @param {object} payload
 * @returns {Promise<object>} AppointmentResponse
 */
export async function rescheduleAppointment(appointmentId, payload) {
  return apiFetch(`/appointments/${encodeURIComponent(appointmentId)}/reschedule`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

/**
 * Cancel an appointment and release its time slot.
 * @param {string} appointmentId
 * @param {string|null} cancellationReason
 * @returns {Promise<object>} AppointmentResponse
 */
export async function cancelAppointment(appointmentId, cancellationReason = null) {
  return apiFetch(`/appointments/${encodeURIComponent(appointmentId)}/cancel`, {
    method: 'PATCH',
    body: JSON.stringify(
      cancellationReason && cancellationReason.trim()
        ? { cancellation_reason: cancellationReason.trim() }
        : {}
    ),
  });
}

/**
 * Update appointment status (Confirmed, Completed, No-show, Scheduled, Cancelled).
 * @param {string} appointmentId
 * @param {{ status: string, clinical_notes?: string, cancellation_reason?: string }} payload
 * @returns {Promise<object>} AppointmentResponse
 */
export async function updateAppointmentStatus(appointmentId, payload) {
  return apiFetch(`/appointments/${encodeURIComponent(appointmentId)}/status`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

// ── Clinic Billing & Payment Management (Phase 21) ───────────────────────────

/**
 * Retrieve clinic-wide billing analytics, monthly revenue, and patient directory (Admin only).
 * @returns {Promise<object>} AdminBillingDashboardResponse
 */
export async function getAdminBillingDashboard() {
  return apiFetch('/billing/dashboard');
}

/**
 * Search and filter clinic invoices (Admin only).
 * @param {object} opts
 * @returns {Promise<object>} InvoiceListResponse
 */
export async function getBillingInvoices({
  search = null,
  statusFilter = null,
  patientId = null,
  dateFrom = null,
  dateTo = null,
} = {}) {
  const params = new URLSearchParams();
  if (search && search.trim()) params.set('search', search.trim());
  if (statusFilter && statusFilter !== 'all') params.set('status_filter', statusFilter);
  if (patientId) params.set('patient_id', patientId);
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  const qs = params.toString();
  return apiFetch(`/billing/invoices${qs ? `?${qs}` : ''}`);
}

/**
 * Create a new patient invoice (Admin only; backend computes final totals).
 * @param {object} payload
 * @returns {Promise<object>} InvoiceResponse
 */
export async function createBillingInvoice(payload) {
  return apiFetch('/billing/invoices', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Edit an eligible unpaid invoice with zero payments (Admin only).
 * @param {string} invoiceId
 * @param {object} payload
 * @returns {Promise<object>} InvoiceResponse
 */
export async function updateBillingInvoice(invoiceId, payload) {
  return apiFetch(`/billing/invoices/${encodeURIComponent(invoiceId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

/**
 * Void an unpaid invoice without deleting financial records (Admin only).
 * @param {string} invoiceId
 * @param {string|null} voidReason
 * @returns {Promise<object>} InvoiceResponse
 */
export async function voidBillingInvoice(invoiceId, voidReason = null) {
  return apiFetch(`/billing/invoices/${encodeURIComponent(invoiceId)}/void`, {
    method: 'POST',
    body: JSON.stringify(
      voidReason && voidReason.trim() ? { void_reason: voidReason.trim() } : {}
    ),
  });
}

/**
 * Record a manual payment against an invoice (Admin only).
 * @param {string} invoiceId
 * @param {object} payload
 * @returns {Promise<object>} { payment, invoice }
 */
export async function recordBillingPayment(invoiceId, payload) {
  return apiFetch(`/billing/invoices/${encodeURIComponent(invoiceId)}/payments`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Retrieve clinic payment history (Admin only).
 * @param {object} opts
 * @returns {Promise<object>} PaymentListResponse
 */
export async function getBillingPayments({
  patientId = null,
  invoiceId = null,
  paymentMethod = null,
} = {}) {
  const params = new URLSearchParams();
  if (patientId) params.set('patient_id', patientId);
  if (invoiceId) params.set('invoice_id', invoiceId);
  if (paymentMethod && paymentMethod !== 'all') params.set('payment_method', paymentMethod);
  const qs = params.toString();
  return apiFetch(`/billing/payments${qs ? `?${qs}` : ''}`);
}

/**
 * Retrieve read-only invoices, balances, and payments for the authenticated patient.
 * @returns {Promise<object>} PatientBillingSummaryResponse
 */
export async function getMyBilling() {
  return apiFetch('/billing/my');
}

/**
 * Retrieve read-only billing summary for an assigned patient (Physiotherapist / Admin).
 * @param {string} patientId
 * @returns {Promise<object>} PatientBillingSummaryResponse
 */
export async function getPatientBillingSummary(patientId) {
  return apiFetch(`/billing/patients/${encodeURIComponent(patientId)}/summary`);
}

/**
 * Retrieve single invoice detail.
 * @param {string} invoiceId
 * @returns {Promise<object>} InvoiceResponse
 */
export async function getBillingInvoiceDetail(invoiceId) {
  return apiFetch(`/billing/invoices/${encodeURIComponent(invoiceId)}`);
}

/**
 * Download formatted PDF invoice (Admin or owning Patient).
 * @param {string} invoiceId
 * @param {string} [invoiceNumber]
 */
export async function downloadInvoicePdf(invoiceId, invoiceNumber = null) {
  const blob = await apiFetchBlob(`/billing/invoices/${encodeURIComponent(invoiceId)}/pdf`);
  const safeName = invoiceNumber ? `${invoiceNumber}.pdf` : `invoice-${invoiceId}.pdf`;
  triggerBrowserFileDownload(blob, safeName);
  return blob;
}

// ── Clinic Profile & Settings (Phase 22) ─────────────────────────────────────

/**
 * Retrieve read-only public/operational clinic profile for authenticated users.
 * @returns {Promise<object>} PublicClinicProfileResponse
 */
export async function getClinicProfile() {
  return apiFetch('/clinic/profile');
}

/**
 * Retrieve complete clinic configuration and notification preferences (Admin only).
 * @returns {Promise<object>} ClinicSettingsResponse
 */
export async function getAdminClinicSettings() {
  return apiFetch('/clinic/settings');
}

/**
 * Update Clinic Profile & Settings (Admin only).
 * @param {object} payload
 * @returns {Promise<object>} ClinicSettingsResponse
 */
export async function updateAdminClinicSettings(payload) {
  return apiFetch('/clinic/settings', {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

// ── Advanced Reports & Exports (Phase 23) ───────────────────────────────────

/**
 * Retrieve Admin clinic reports across overview, patient activity, physio workload,
 * appointments, billing, exercise usage, and period comparisons.
 */
export async function getAdminReports({
  dateFrom = null,
  dateTo = null,
  granularity = 'monthly',
} = {}) {
  const params = new URLSearchParams({ granularity });
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  return apiFetch(`/reports/admin?${params.toString()}`);
}

/** Download Admin CSV report for a selected dataset section. */
export async function downloadAdminReportCsv({
  section = 'summary',
  dateFrom = null,
  dateTo = null,
  granularity = 'monthly',
} = {}) {
  const params = new URLSearchParams({ section, granularity });
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  const blob = await apiFetchBlob(`/reports/admin/export/csv?${params.toString()}`);
  triggerBrowserFileDownload(blob, `clinic-report-${section}-${granularity}.csv`);
  return blob;
}

/** Download multi-sheet Excel (.xlsx) workbook for Admin clinic reports. */
export async function downloadAdminReportXlsx({
  dateFrom = null,
  dateTo = null,
  granularity = 'monthly',
} = {}) {
  const params = new URLSearchParams({ granularity });
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  const blob = await apiFetchBlob(`/reports/admin/export/xlsx?${params.toString()}`);
  triggerBrowserFileDownload(blob, `clinic-analytics-${granularity}.xlsx`);
  return blob;
}

/** Download Admin Clinic Operations & Analytics PDF report. */
export async function downloadAdminReportPdf({
  dateFrom = null,
  dateTo = null,
  granularity = 'monthly',
} = {}) {
  const params = new URLSearchParams({ granularity });
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  const blob = await apiFetchBlob(`/reports/admin/export/pdf?${params.toString()}`);
  triggerBrowserFileDownload(blob, `clinic-analytics-${granularity}.pdf`);
  return blob;
}

/** Retrieve Physiotherapist caseload progress, adherence, ROM, and appointment reports. */
export async function getTherapistReports({
  dateFrom = null,
  dateTo = null,
  granularity = 'monthly',
} = {}) {
  const params = new URLSearchParams({ granularity });
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  return apiFetch(`/reports/therapist?${params.toString()}`);
}

/** Download authorized assigned patient progress report to PDF (Physiotherapist). */
export async function downloadTherapistPatientPdfReport(patientId, period = 'weekly') {
  const blob = await apiFetchBlob(
    `/reports/therapist/patients/${encodeURIComponent(patientId)}/export/pdf?period=${encodeURIComponent(period)}`
  );
  triggerBrowserFileDownload(blob, `patient-${patientId}-report-${period}.pdf`);
  return blob;
}

/** Retrieve authenticated patient's personal rehabilitation & appointment history report. */
export async function getPatientReports({
  period = 'all',
  dateFrom = null,
  dateTo = null,
} = {}) {
  const params = new URLSearchParams({ period });
  if (dateFrom) params.set('date_from', dateFrom);
  if (dateTo) params.set('date_to', dateTo);
  return apiFetch(`/reports/patient?${params.toString()}`);
}

/** Download personal patient progress report PDF via /reports/patient/export/pdf. */
export async function downloadPatientPersonalPdfReport(period = 'weekly') {
  const blob = await apiFetchBlob(`/reports/patient/export/pdf?period=${encodeURIComponent(period)}`);
  triggerBrowserFileDownload(blob, `rehab-personal-report-${period}.pdf`);
  return blob;
}

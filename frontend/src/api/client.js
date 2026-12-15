/**
 * API client for the AI Rehabilitation Coach backend.
 *
 * All functions return parsed JSON or throw an Error with a user-friendly
 * message extracted from the server's response body.
 */

const BASE_URL = 'http://127.0.0.1:8000/api/v1';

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
 * @throws {Error} with a descriptive message on non-2xx responses
 */
async function apiFetch(path, options = {}) {
  const token = localStorage.getItem('rehab_token');

  const headers = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers ?? {}),
  };

  const response = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  });

  // Parse body regardless of status — the server always returns JSON
  let body;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (!response.ok) {
    // FastAPI returns { "detail": "..." } for errors
    const message =
      (body && (body.detail || body.message)) ||
      `Request failed with status ${response.status}`;
    throw new Error(message);
  }

  return body;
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
 * Register a new user account.
 * @returns {{ message: string, user: object }}
 */
export async function register(full_name, email, password, role = 'patient') {
  return apiFetch('/auth/register', {
    method: 'POST',
    body: JSON.stringify({ full_name, email, password, role }),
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
export async function getMyAnalytics() {
  return apiFetch('/progress/analytics');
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
 * @returns {object[]} ExerciseAnalyticsSummary[]
 */
export async function getMyExerciseProgress(exercise = null) {
  const query = exercise ? `?exercise=${encodeURIComponent(exercise)}` : '';
  return apiFetch(`/progress/exercises${query}`);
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
// Phase 17 — Patient Notifications
// ---------------------------------------------------------------------------

/**
 * Retrieve all notifications for the authenticated patient.
 * @returns {Promise<object>} NotificationListResponse { notifications: [], unread_count, total }
 */
export async function getNotifications() {
  return apiFetch('/notifications');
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

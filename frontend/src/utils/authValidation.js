/**
 * Client-side form validation helpers for LoginPage and RegisterPage.
 * Mirrors backend constraints in backend/app/schemas/auth.py without exposing credentials.
 */

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Return true when an email string matches a basic valid format after trimming.
 * @param {string|null|undefined} email
 * @returns {boolean}
 */
export function isValidEmail(email) {
  return EMAIL_PATTERN.test(String(email || '').trim());
}

/**
 * Validate login inputs prior to calling /auth/login.
 * @param {{ email?: string, password?: string }} fields
 * @returns {string} Validation error message, or '' if valid.
 */
export function validateLoginFields({ email, password } = {}) {
  const trimmedEmail = String(email || '').trim();
  if (!trimmedEmail) {
    return 'Please enter your email address.';
  }
  if (!isValidEmail(trimmedEmail)) {
    return 'Please enter a valid email address.';
  }
  if (!password) {
    return 'Please enter your password.';
  }
  return '';
}

/**
 * Validate public patient registration inputs prior to calling /auth/register.
 * @param {{ fullName?: string, email?: string, password?: string }} fields
 * @returns {string} Validation error message, or '' if valid.
 */
export function validateRegistrationFields({ fullName, email, password } = {}) {
  const trimmedName = String(fullName || '').trim();
  if (trimmedName.length < 2) {
    return 'Please enter your full name (at least 2 characters).';
  }
  if (trimmedName.length > 100) {
    return 'Full name must be 100 characters or fewer.';
  }

  const trimmedEmail = String(email || '').trim();
  if (!trimmedEmail) {
    return 'Please enter your email address.';
  }
  if (!isValidEmail(trimmedEmail)) {
    return 'Please enter a valid email address.';
  }

  const rawPassword = String(password || '');
  if (rawPassword.length < 8) {
    return 'Password must be at least 8 characters long.';
  }
  if (new TextEncoder().encode(rawPassword).length > 72) {
    return 'Password must be 72 UTF-8 bytes or fewer.';
  }
  return '';
}

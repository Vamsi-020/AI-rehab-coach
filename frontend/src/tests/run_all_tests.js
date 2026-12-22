/**
 * Test Runner for AI Rehabilitation Coach Frontend.
 * Runs all active phase test suites sequentially.
 */

import { execSync } from 'child_process';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const suites = [
  'pose_foundation.test.js',
  'landmark_processing.test.js',
  'joint_angle.test.js',
  'exercise_analyzer.test.js',
  'rep_counter.test.js',
  'shoulder_abduction_runtime.test.js',
  'movement_quality.test.js',
  'feedback_engine.test.js',
  'session_integration.test.js',
  'progress_analytics.test.js',
  'physio_dashboard.test.js',
  'patient_routine_notifications.test.js',
  'role_handling.test.js',
  'admin_dashboard.test.js',
  'phase7_patient_workflows.test.js',
  'phase10_ai_accuracy.test.js',
  'phase11_analytics.test.js',
  'phase12_voice_guidance.test.js',
  'bilingual_voice_coach.test.js',
  'session_render_guard.test.js',
  'phase13_security.test.js',
  'phase14_deployment.test.js',
  'opening_animation.test.js',
  'phase20_appointments.test.js',
  'phase21_billing.test.js',
  'phase22_clinic_settings.test.js',
  'phase23_reports.test.js',
  'phase24_notifications.test.js',
  'phase25_patient_app.test.js',
  'phase26_audit.test.js',
  'exercise_consistency.test.js',
  'patient_approval_ui.test.js',
];


console.log(`\n========================================`);
console.log(`Running Frontend Test Suite (${suites.length} files)`);
console.log(`========================================\n`);

let passedSuites = 0;

for (const suite of suites) {
  const suitePath = path.join(__dirname, suite);
  try {
    execSync(`node "${suitePath}"`, { stdio: 'inherit' });
    passedSuites++;
  } catch (err) {
    console.error(`\nFAILED: ${suite}`);
    process.exit(1);
  }
}

console.log(`\n========================================`);
console.log(`SUCCESS: All ${passedSuites}/${suites.length} test suites passed!`);
console.log(`========================================\n`);

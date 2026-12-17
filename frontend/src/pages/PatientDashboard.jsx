import React, { useState, useEffect, useCallback } from 'react';
import {
  ActivityIcon,
  AwardIcon,
  BellIcon,
  CalendarIcon,
  CheckCircleIcon,
  DumbbellIcon,
  PlayIcon,
  RefreshIcon,
  SparklesIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import Card from '../components/common/Card';
import NavigationTabs from '../components/common/NavigationTabs';
import PageHeader from '../components/common/PageHeader';
import ProgressCard from '../components/progress/ProgressCard';
import Sidebar from '../components/common/Sidebar';
import PatientBillingPanel from '../components/billing/PatientBillingPanel';
import { useAuth } from '../context/AuthContext';
import {
  getClinicProfile,
  getMyAppointments,
  getMyHistory,
  getMyPrescriptions,
  getMyProgress,
  getNotifications,
} from '../api/client';
import {
  formatAppointmentType,
  getAppointmentStatusBadge,
} from '../components/appointments/AppointmentScheduler';
import { syncOfflineSessions } from '../services/sessionController';
import { isExerciseActive, isSupportedExercise } from '../services/exerciseDefinitions';

/**
 * Derive real dashboard metrics and latest physiotherapist clinical feedback
 * strictly from stored API responses — never returning fabricated sample numbers.
 */
export function buildPatientDashboardViewModel(progressSummary, notifications = [], prescriptions = []) {
  const sessionCount = Number(progressSummary?.session_count ?? 0);
  const hasSessions = sessionCount > 0;
  const avgAccuracy = hasSessions ? Number(progressSummary?.avg_form_accuracy_pct ?? 0) : 0;
  const overallScore = hasSessions ? Number(progressSummary?.overall_recovery_score ?? 0) : null;
  const weeklyAdherence = hasSessions ? Number(progressSummary?.weekly_adherence_pct ?? 0) : 0;
  const peakAngle = progressSummary?.peak_angle_degrees ?? null;
  const activeStreak = Number(progressSummary?.active_streak_days ?? 0);

  const feedbackItems = [];
  if (Array.isArray(notifications)) {
    for (const n of notifications) {
      if (n?.type === 'clinical_feedback' && n?.message) {
        feedbackItems.push({
          id: n.id,
          source: 'clinical_feedback',
          title: n.title || 'Clinical Feedback',
          message: n.message,
          created_at: n.created_at || null,
        });
      }
    }
  }
  if (Array.isArray(prescriptions)) {
    for (const p of prescriptions) {
      if (p?.custom_instructions && p.custom_instructions.trim()) {
        feedbackItems.push({
          id: `rx-${p.id}`,
          source: 'prescription',
          title: p.exercise_name ? `${p.exercise_name} Guidance` : 'Prescription Guidance',
          message: p.custom_instructions.trim(),
          created_at: p.updated_at || p.created_at || null,
        });
      }
    }
  }

  return {
    sessionCount,
    hasSessions,
    avgAccuracy,
    overallScore,
    weeklyAdherence,
    peakAngle,
    activeStreak,
    latestFeedback: feedbackItems.length > 0 ? feedbackItems[0] : null,
    feedbackItems,
  };
}

function formatDateShort(isoString) {
  if (!isoString) return '';
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

// ─── Prescribed Exercise Item ─────────────────────────────────────────────────

const PrescribedExerciseItem = ({ assignment, onStartExercise }) => {
  const effectiveActive =
    typeof assignment.exercise_is_active === 'boolean'
      ? assignment.exercise_is_active
      : isExerciseActive(assignment.exercise_slug);
  const isAiSupported = isSupportedExercise(assignment.exercise_slug);
  const isAvailable = effectiveActive && isAiSupported;
  return (
    <div
      id={`prescription-item-${assignment.id}`}
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '16px',
        background: isAvailable ? 'var(--primary-50, #eff6ff)' : 'var(--bg-subtle, #f8fafc)',
        borderRadius: 'var(--radius-md)',
        border: isAvailable
          ? '1px solid var(--primary-200, #bfdbfe)'
          : '1px solid var(--border-subtle, #e2e8f0)',
        gap: 12,
        flexWrap: 'wrap',
        opacity: isAvailable ? 1 : 0.85,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, flex: 1 }}>
        <div
          style={{
            width: 44,
            height: 44,
            borderRadius: 'var(--radius-md)',
            background: isAvailable ? 'var(--primary-600)' : 'var(--text-muted)',
            color: 'white',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            flexShrink: 0,
          }}
        >
          <DumbbellIcon size={20} />
        </div>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <h4 style={{ margin: '0 0 3px', fontSize: '1rem', color: 'var(--primary-900)' }}>
              {assignment.exercise_name || 'Prescribed Exercise'}
            </h4>
            {!isAvailable && (
              <span className="badge badge-neutral">Temporarily Inactive</span>
            )}
          </div>
          <p style={{ margin: '0 0 2px', fontSize: '0.82rem', color: 'var(--primary-700)' }}>
            {assignment.prescribed_sets} sets × {assignment.prescribed_reps} reps
            {assignment.affected_side ? ` • ${assignment.affected_side} side` : ''}
            {assignment.target_rom_degrees ? ` • Target ROM: ${assignment.target_rom_degrees}°` : ''}
            {assignment.frequency_per_week ? ` • ${assignment.frequency_per_week}×/week` : ''}
          </p>
          {(assignment.start_date || assignment.end_date) && (
            <p style={{ margin: '0 0 2px', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              Schedule: {assignment.start_date ? String(assignment.start_date).slice(0, 10) : 'Active'}
              {assignment.end_date ? ` → ${String(assignment.end_date).slice(0, 10)}` : ''}
            </p>
          )}
          {!isAvailable && (
            <p style={{ margin: '2px 0', fontSize: '0.76rem', color: 'var(--text-muted)' }}>
              This exercise is temporarily unavailable. Contact your physiotherapist to switch to an active shoulder routine.
            </p>
          )}
          {assignment.custom_instructions && (
            <p style={{ margin: 0, fontSize: '0.78rem', color: 'var(--primary-600)', fontStyle: 'italic', maxWidth: 420 }}>
              <SparklesIcon size={11} style={{ marginRight: 4, display: 'inline', verticalAlign: 'middle' }} />
              {assignment.custom_instructions}
            </p>
          )}
        </div>
      </div>
      <Button
        id={`start-exercise-btn-${assignment.id}`}
        variant={isAvailable ? 'primary' : 'outline'}
        size="sm"
        icon={PlayIcon}
        disabled={!isAvailable}
        onClick={() => isAvailable && onStartExercise(assignment)}
      >
        {isAvailable ? 'Start Exercise' : 'Unavailable'}
      </Button>
    </div>
  );
};

// ─── Main PatientDashboard ────────────────────────────────────────────────────

const PatientDashboard = ({ onNavigate, initialTab = 'overview' }) => {
  const { user, isAuthenticated } = useAuth();
  const [activeTab, setActiveTab] = useState(initialTab);

  const [progressSummary, setProgressSummary] = useState(null);
  const [progressError, setProgressError] = useState(false);
  const [loadingProgress, setLoadingProgress] = useState(false);

  const [prescriptions, setPrescriptions] = useState([]);
  const [loadingPrescriptions, setLoadingPrescriptions] = useState(false);
  const [prescriptionsError, setPrescriptionsError] = useState(false);

  const [notifications, setNotifications] = useState([]);
  const [recentSessions, setRecentSessions] = useState([]);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [appointmentsData, setAppointmentsData] = useState({ upcoming: [], past: [], total: 0 });
  const [loadingAppointments, setLoadingAppointments] = useState(false);
  const [clinicProfile, setClinicProfile] = useState(null);

  const fetchDashboardData = useCallback(() => {
    if (!isAuthenticated) return;

    setLoadingProgress(true);
    setProgressError(false);
    setLoadingPrescriptions(true);
    setPrescriptionsError(false);
    setLoadingAppointments(true);
    setLoadingSessions(true);

    syncOfflineSessions({ isAuthenticated })
      .catch(() => ({ syncedCount: 0 }))
      .finally(() => {
        getMyProgress()
          .then((data) => setProgressSummary(data || null))
          .catch(() => setProgressError(true))
          .finally(() => setLoadingProgress(false));

        getMyHistory({ page: 1, pageSize: 4 })
          .then((res) => {
            setRecentSessions(Array.isArray(res?.sessions) ? res.sessions : []);
          })
          .catch(() => setRecentSessions([]))
          .finally(() => setLoadingSessions(false));
      });

    getMyPrescriptions()
      .then((data) => {
        setPrescriptions(Array.isArray(data?.assignments) ? data.assignments : []);
      })
      .catch(() => setPrescriptionsError(true))
      .finally(() => setLoadingPrescriptions(false));

    getNotifications()
      .then((data) => {
        setNotifications(Array.isArray(data?.notifications) ? data.notifications : []);
      })
      .catch(() => setNotifications([]));

    getMyAppointments()
      .then((data) => {
        setAppointmentsData({
          upcoming: Array.isArray(data?.upcoming) ? data.upcoming : [],
          past: Array.isArray(data?.past) ? data.past : [],
          total: Number(data?.total ?? 0),
        });
      })
      .catch(() => setAppointmentsData({ upcoming: [], past: [], total: 0 }))
      .finally(() => setLoadingAppointments(false));

    getClinicProfile()
      .then((res) => setClinicProfile(res || null))
      .catch(() => {});
  }, [isAuthenticated]);

  useEffect(() => {
    fetchDashboardData();
  }, [fetchDashboardData]);

  useEffect(() => {
    if (!isAuthenticated || typeof window === 'undefined') return undefined;
    const handleOnline = () => {
      fetchDashboardData();
    };
    window.addEventListener('online', handleOnline);
    return () => window.removeEventListener('online', handleOnline);
  }, [isAuthenticated, fetchDashboardData]);

  const vm = buildPatientDashboardViewModel(progressSummary, notifications, prescriptions);
  const firstName = user?.full_name ? user.full_name.split(' ')[0] : 'Patient';
  const activeExecutableCount = prescriptions.filter((p) => {
    const activeInCatalog =
      typeof p.exercise_is_active === 'boolean'
        ? p.exercise_is_active
        : isExerciseActive(p.exercise_slug);
    return activeInCatalog && isSupportedExercise(p.exercise_slug);
  }).length;
  const hasPrescriptions = prescriptions.length > 0;

  const handleStartPrescribedExercise = (assignment) => {
    onNavigate('session', { ...assignment, is_prescribed: true });
  };

  const unreadNotifCount = notifications.filter((n) => !n.is_read).length;
  const sidebarActivePage =
    activeTab === 'billing'
      ? 'patient-billing'
      : activeTab === 'appointments'
      ? 'patient-appointments'
      : 'patient-dashboard';

  return (
    <div className="dashboard-layout">
      <Sidebar
        activePage={sidebarActivePage}
        onNavigate={onNavigate}
      />

      <main className="dashboard-content">
        <PageHeader
          badge={vm.hasSessions ? 'Patient App • Live Synced' : 'Patient App'}
          title={`Welcome back, ${firstName}!`}
          description={
            activeExecutableCount > 0
              ? `You have ${activeExecutableCount} active exercise prescription${activeExecutableCount > 1 ? 's' : ''} assigned.`
              : hasPrescriptions
              ? 'Your existing prescriptions reference temporarily inactive exercises. Contact your physiotherapist for an active shoulder routine.'
              : 'Select an exercise from the library or contact your physiotherapist for a routine.'
          }
          action={
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <Button variant="outline" size="md" icon={RefreshIcon} onClick={fetchDashboardData}>
                Refresh
              </Button>
              <Button
                variant="primary"
                size="md"
                icon={PlayIcon}
                onClick={() =>
                  hasPrescriptions
                    ? handleStartPrescribedExercise(prescriptions[0])
                    : onNavigate('exercises')
                }
              >
                {hasPrescriptions ? 'Start Prescribed Routine' : 'Choose Exercise'}
              </Button>
            </div>
          }
        />

        {/* Mobile-First Quick Action Grid */}
        {activeTab === 'overview' && (
          <div className="patient-mobile-quickbar">
            <Button variant="primary" size="md" icon={PlayIcon} onClick={() => onNavigate('exercises')}>
              Exercise Library
            </Button>
            <Button variant="outline" size="md" icon={ActivityIcon} onClick={() => onNavigate('progress')}>
              View Progress
            </Button>
          </div>
        )}

        <NavigationTabs
          tabs={[
            { id: 'overview', label: 'Overview & Routine' },
            { id: 'appointments', label: `Appointments (${appointmentsData.upcoming.length})` },
            { id: 'billing', label: 'My Billing' },
          ]}
          activeTab={activeTab}
          onTabChange={setActiveTab}
        />

        {activeTab === 'billing' ? (
          <PatientBillingPanel />
        ) : activeTab === 'appointments' ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            {clinicProfile && (
              <Card
                title={clinicProfile.clinic_name || 'Clinic Contact & Hours'}
                subtitle={`Operating hours: ${clinicProfile.opening_time || '09:00'}–${clinicProfile.closing_time || '18:00'} (${clinicProfile.timezone || 'UTC'})`}
              >
                <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', fontSize: '0.86rem', color: 'var(--text-body)' }}>
                  {clinicProfile.phone && <span><strong>Phone:</strong> {clinicProfile.phone}</span>}
                  {clinicProfile.email && <span><strong>Email:</strong> {clinicProfile.email}</span>}
                  {clinicProfile.address && <span><strong>Address:</strong> {clinicProfile.address}</span>}
                </div>
              </Card>
            )}
            <Card
              title="My Clinic Appointments"
              subtitle="Upcoming scheduled visits and appointment history (read-only view)"
              badge={<CalendarIcon size={16} />}
            >
              {loadingAppointments ? (
                <div style={{ padding: '1.5rem 0', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
                  Loading your appointments…
                </div>
              ) : appointmentsData.upcoming.length === 0 && appointmentsData.past.length === 0 ? (
                <div style={{ padding: '1.5rem', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
                  No appointments scheduled yet. Your clinic administrator or physiotherapist will schedule visits for you.
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
                  {appointmentsData.upcoming.length > 0 && (
                    <div>
                      <h4 style={{ margin: '0 0 10px', fontSize: '0.92rem', color: 'var(--text-main)' }}>
                        Upcoming Appointments ({appointmentsData.upcoming.length})
                      </h4>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                        {appointmentsData.upcoming.map((appt) => (
                          <div
                            key={appt.id}
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              padding: '12px 16px',
                              borderRadius: 'var(--radius-md)',
                              border: '1px solid var(--primary-200, #bfdbfe)',
                              background: 'var(--primary-50, #eff6ff)',
                              flexWrap: 'wrap',
                              gap: 10,
                            }}
                          >
                            <div>
                              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                                <strong style={{ color: 'var(--text-main)' }}>
                                  {appt.appointment_date} • {appt.start_time}–{appt.end_time}
                                </strong>
                                {getAppointmentStatusBadge(appt.status)}
                                <span className="badge badge-neutral">
                                  {formatAppointmentType(appt.appointment_type)}
                                </span>
                              </div>
                              <div style={{ fontSize: '0.84rem', color: 'var(--text-muted)', marginTop: 4 }}>
                                Physiotherapist: {appt.therapist_name} • {appt.reason} ({appt.timezone})
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {appointmentsData.past.length > 0 && (
                    <div>
                      <h4 style={{ margin: '0 0 10px', fontSize: '0.92rem', color: 'var(--text-main)' }}>
                        Appointment History ({appointmentsData.past.length})
                      </h4>
                      <div className="data-table-wrapper">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>Date &amp; Time</th>
                              <th>Physiotherapist</th>
                              <th>Type &amp; Reason</th>
                              <th>Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {appointmentsData.past.map((appt) => (
                              <tr key={appt.id}>
                                <td style={{ whiteSpace: 'nowrap' }}>
                                  {appt.appointment_date} • {appt.start_time}–{appt.end_time}
                                </td>
                                <td>{appt.therapist_name}</td>
                                <td>
                                  {formatAppointmentType(appt.appointment_type)} — {appt.reason}
                                </td>
                                <td>{getAppointmentStatusBadge(appt.status)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </Card>
          </div>
        ) : (
          <>
            {/* Real Progress Metric Highlights (no fabricated numbers) */}
        <div className="dashboard-grid" style={{ marginBottom: 28 }}>
          <div className="col-3">
            <ProgressCard
              title="Recovery Activity Index"
              value={
                loadingProgress
                  ? '...'
                  : vm.overallScore !== null
                  ? String(vm.overallScore)
                  : '--'
              }
              unit={vm.overallScore !== null ? '/ 100' : ''}
              trend={
                progressError
                  ? 'Metrics unavailable'
                  : vm.hasSessions
                  ? `Avg form: ${vm.avgAccuracy}%`
                  : 'Complete a session to compute'
              }
              trendDirection={vm.overallScore !== null && vm.overallScore >= 70 ? 'positive' : 'neutral'}
              progressPercentage={vm.overallScore ?? 0}
              icon={AwardIcon}
              subtitle="Derived from stored sessions"
            />
          </div>

          <div className="col-3">
            <ProgressCard
              title="Logged Sessions"
              value={loadingProgress ? '...' : String(vm.sessionCount)}
              unit="Total"
              trend={
                progressError
                  ? 'Metrics unavailable'
                  : vm.hasSessions
                  ? `Weekly adherence: ${vm.weeklyAdherence}%`
                  : '0% weekly adherence'
              }
              trendDirection={vm.weeklyAdherence >= 50 ? 'positive' : 'neutral'}
              progressPercentage={vm.weeklyAdherence}
              icon={CheckCircleIcon}
              subtitle="Verified database records"
            />
          </div>

          <div className="col-3">
            <ProgressCard
              title="Peak Joint Angle"
              value={
                loadingProgress
                  ? '...'
                  : vm.peakAngle !== null
                  ? String(vm.peakAngle)
                  : '--'
              }
              unit={vm.peakAngle !== null ? '°' : ''}
              trend={
                progressError
                  ? 'Metrics unavailable'
                  : vm.peakAngle !== null
                  ? 'All-time recorded maximum'
                  : 'No joint angles recorded yet'
              }
              trendDirection={vm.peakAngle !== null ? 'positive' : 'neutral'}
              progressPercentage={vm.peakAngle !== null ? Math.min(100, Math.round((vm.peakAngle / 180) * 100)) : 0}
              icon={ActivityIcon}
              subtitle="Across tracked sessions"
            />
          </div>

          <div className="col-3">
            <ProgressCard
              title="Active Streak"
              value={loadingProgress ? '...' : String(vm.activeStreak)}
              unit="Days"
              trend={
                progressError
                  ? 'Metrics unavailable'
                  : vm.activeStreak > 0
                  ? 'Consecutive active days'
                  : 'No active streak yet'
              }
              trendDirection={vm.activeStreak > 0 ? 'positive' : 'neutral'}
              progressPercentage={Math.min(100, vm.activeStreak * 15)}
              icon={SparklesIcon}
              subtitle="Based on session dates"
            />
          </div>
        </div>

        {/* Today's Prescribed Exercises & Physiotherapist Feedback */}
        <div className="dashboard-grid">
          <div className="col-8">
            <Card
              title="Today's Prescribed Routine"
              subtitle={
                hasPrescriptions
                  ? `${prescriptions.length} active prescription${prescriptions.length > 1 ? 's' : ''} from your physiotherapist`
                  : 'Prescribed exercise routine'
              }
              action={
                <div style={{ display: 'flex', gap: 8 }}>
                  <Button variant="ghost" size="sm" onClick={fetchDashboardData}>
                    Refresh
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => onNavigate('exercises')}>
                    View All Exercises
                  </Button>
                </div>
              }
            >
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {loadingPrescriptions && (
                  <div style={{ padding: '24px 0', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
                    Loading your prescribed routine…
                  </div>
                )}

                {!loadingPrescriptions && prescriptionsError && (
                  <div style={{ padding: '24px 16px', textAlign: 'center' }}>
                    <p style={{ color: 'var(--text-muted)', fontSize: '0.875rem', margin: '0 0 12px' }}>
                      Unable to load prescribed routine.
                    </p>
                    <Button variant="outline" size="sm" onClick={fetchDashboardData}>
                      Retry
                    </Button>
                  </div>
                )}

                {!loadingPrescriptions && !prescriptionsError && !hasPrescriptions && (
                  <div style={{ padding: '32px 16px', textAlign: 'center' }}>
                    <DumbbellIcon size={32} style={{ color: 'var(--text-muted)', opacity: 0.4, marginBottom: 10 }} />
                    <p style={{ color: 'var(--text-muted)', fontSize: '0.875rem', margin: '0 0 4px', fontWeight: 600 }}>
                      No active prescriptions assigned yet.
                    </p>
                    <p style={{ color: 'var(--text-muted)', fontSize: '0.82rem', margin: '0 0 16px' }}>
                      Your physiotherapist has not assigned any active exercises. Browse the library to practice freely.
                    </p>
                    <Button variant="outline" size="sm" onClick={() => onNavigate('exercises')}>
                      Browse Exercise Library
                    </Button>
                  </div>
                )}

                {!loadingPrescriptions &&
                  !prescriptionsError &&
                  prescriptions.map((assignment) => (
                    <PrescribedExerciseItem
                      key={assignment.id}
                      assignment={assignment}
                      onStartExercise={handleStartPrescribedExercise}
                    />
                  ))}
              </div>
            </Card>
          </div>

          <div className="col-4">
            <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
              {/* Real Physiotherapist Clinical Feedback Card */}
              <Card
                title="Physiotherapist Feedback"
                subtitle="Latest Clinical Note"
                badge={
                  vm.latestFeedback ? (
                    <span className="badge badge-primary">
                      {vm.latestFeedback.source === 'clinical_feedback' ? 'Clinician Note' : 'Prescription'}
                    </span>
                  ) : null
                }
              >
                {vm.latestFeedback ? (
                  <div style={{ fontSize: '0.9rem', color: 'var(--text-body)', lineHeight: '1.6' }}>
                    <div style={{ fontWeight: 600, fontSize: '0.84rem', marginBottom: 4 }}>
                      {vm.latestFeedback.title}
                    </div>
                    <p style={{ margin: '0 0 10px' }}>{vm.latestFeedback.message}</p>
                    {vm.latestFeedback.created_at && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                        <CalendarIcon size={14} />
                        <span>{formatDateShort(vm.latestFeedback.created_at)}</span>
                      </div>
                    )}
                  </div>
                ) : (
                  <div style={{ fontSize: '0.86rem', color: 'var(--text-muted)', lineHeight: 1.5 }}>
                    No physiotherapist feedback or clinical notes have been recorded for your account yet.
                  </div>
                )}
              </Card>

              <Card title="AI Camera Guidance" subtitle="Setup Advice">
                <p style={{ fontSize: '0.88rem', color: 'var(--text-muted)', margin: '0 0 16px', lineHeight: '1.5' }}>
                  Position your camera 6-8 feet away in a well-lit space so key body landmarks remain clearly visible.
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  fullWidth
                  onClick={() =>
                    hasPrescriptions
                      ? handleStartPrescribedExercise(prescriptions[0])
                      : onNavigate('exercises')
                  }
                >
                  {hasPrescriptions ? 'Open Prescribed Session' : 'Select Exercise'}
                </Button>
              </Card>

              {/* Recent Notifications Summary Card */}
              <Card
                title="Notifications"
                subtitle={unreadNotifCount > 0 ? `${unreadNotifCount} unread alert(s)` : 'Recent updates'}
                badge={<BellIcon size={16} />}
                action={
                  <Button variant="ghost" size="sm" onClick={() => onNavigate('notifications')}>
                    Open All
                  </Button>
                }
              >
                {notifications.length === 0 ? (
                  <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                    No recent notifications. You are all caught up.
                  </p>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {notifications.slice(0, 3).map((n) => (
                      <div
                        key={n.id}
                        style={{
                          padding: '9px 12px',
                          borderRadius: 'var(--radius-md)',
                          background: n.is_read ? 'var(--bg-subtle, #f8fafc)' : 'var(--primary-50, #eff6ff)',
                          border: '1px solid var(--border-subtle, #e2e8f0)',
                        }}
                      >
                        <div style={{ fontWeight: n.is_read ? 600 : 700, fontSize: '0.83rem', color: 'var(--text-main)' }}>
                          {n.title}
                        </div>
                        <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: 2 }}>
                          {n.message}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              {/* Recent Sessions Preview Card */}
              <Card
                title="Recent Sessions"
                subtitle="Latest recorded workouts"
                action={
                  <Button variant="ghost" size="sm" onClick={() => onNavigate('progress')}>
                    History
                  </Button>
                }
              >
                {loadingSessions ? (
                  <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>Loading recent sessions…</p>
                ) : recentSessions.length === 0 ? (
                  <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                    No exercise sessions recorded yet.
                  </p>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {recentSessions.slice(0, 3).map((sess) => (
                      <div
                        key={sess.id}
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          gap: 8,
                          padding: '8px 10px',
                          borderRadius: 'var(--radius-md)',
                          border: '1px solid var(--border-subtle, #e2e8f0)',
                          fontSize: '0.82rem',
                        }}
                      >
                        <div>
                          <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>
                            {sess.exercise_name || sess.exercise_slug}
                          </div>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                            {sess.sets_completed} sets × {sess.reps_completed} reps
                            {sess.created_at ? ` • ${formatDateShort(sess.created_at)}` : ''}
                          </div>
                        </div>
                        <span className="badge badge-neutral">
                          {typeof sess.average_form_accuracy_pct === 'number'
                            ? `${sess.average_form_accuracy_pct}%`
                            : 'Logged'}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>
          </div>
        </div>

        {/* Read-Only Clinic Profile Info & Patient Appointments (Phases 20 & 22) */}
        <div style={{ marginTop: 24, display: 'flex', flexDirection: 'column', gap: 20 }}>
          {clinicProfile && (
            <Card
              title={clinicProfile.clinic_name || 'Clinic Contact & Hours'}
              subtitle={`Operating hours: ${clinicProfile.opening_time || '09:00'}–${clinicProfile.closing_time || '18:00'} (${clinicProfile.timezone || 'UTC'})`}
            >
              <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', fontSize: '0.86rem', color: 'var(--text-body)' }}>
                {clinicProfile.phone && <span><strong>Phone:</strong> {clinicProfile.phone}</span>}
                {clinicProfile.email && <span><strong>Email:</strong> {clinicProfile.email}</span>}
                {clinicProfile.address && <span><strong>Address:</strong> {clinicProfile.address}</span>}
                {clinicProfile.payment_instructions && (
                  <span><strong>Billing Info:</strong> {clinicProfile.payment_instructions}</span>
                )}
              </div>
            </Card>
          )}
          <Card
            title="My Clinic Appointments"
            subtitle="Upcoming scheduled visits and appointment history (read-only view)"
            badge={<CalendarIcon size={16} />}
          >
            {loadingAppointments ? (
              <div style={{ padding: '1.5rem 0', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
                Loading your appointments…
              </div>
            ) : appointmentsData.upcoming.length === 0 && appointmentsData.past.length === 0 ? (
              <div style={{ padding: '1.5rem', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
                No appointments scheduled yet. Your clinic administrator or physiotherapist will schedule visits for you.
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
                {appointmentsData.upcoming.length > 0 && (
                  <div>
                    <h4 style={{ margin: '0 0 10px', fontSize: '0.92rem', color: 'var(--text-main)' }}>
                      Upcoming Appointments ({appointmentsData.upcoming.length})
                    </h4>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                      {appointmentsData.upcoming.map((appt) => (
                        <div
                          key={appt.id}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            padding: '12px 16px',
                            borderRadius: 'var(--radius-md)',
                            border: '1px solid var(--primary-200, #bfdbfe)',
                            background: 'var(--primary-50, #eff6ff)',
                            flexWrap: 'wrap',
                            gap: 10,
                          }}
                        >
                          <div>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                              <strong style={{ color: 'var(--text-main)' }}>
                                {appt.appointment_date} • {appt.start_time}–{appt.end_time}
                              </strong>
                              {getAppointmentStatusBadge(appt.status)}
                              <span className="badge badge-neutral">
                                {formatAppointmentType(appt.appointment_type)}
                              </span>
                            </div>
                            <div style={{ fontSize: '0.84rem', color: 'var(--text-muted)', marginTop: 4 }}>
                              Physiotherapist: {appt.therapist_name} • {appt.reason} ({appt.timezone})
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {appointmentsData.past.length > 0 && (
                  <div>
                    <h4 style={{ margin: '0 0 10px', fontSize: '0.92rem', color: 'var(--text-main)' }}>
                      Appointment History ({appointmentsData.past.length})
                    </h4>
                    <div className="data-table-wrapper">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Date &amp; Time</th>
                            <th>Physiotherapist</th>
                            <th>Type &amp; Reason</th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {appointmentsData.past.map((appt) => (
                            <tr key={appt.id}>
                              <td style={{ whiteSpace: 'nowrap' }}>
                                {appt.appointment_date} • {appt.start_time}–{appt.end_time}
                              </td>
                              <td>{appt.therapist_name}</td>
                              <td>
                                {formatAppointmentType(appt.appointment_type)} — {appt.reason}
                              </td>
                              <td>{getAppointmentStatusBadge(appt.status)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            )}
          </Card>
        </div>
          </>
        )}
      </main>
    </div>
  );
};

export default PatientDashboard;

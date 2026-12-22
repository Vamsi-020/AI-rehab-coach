import React, { useState, useEffect, useCallback } from 'react';
import {
  ActivityIcon,
  AlertCircleIcon,
  CalendarIcon,
  CheckCircleIcon,
  DumbbellIcon,
  RefreshIcon,
  UserIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import Card from '../components/common/Card';
import PageHeader from '../components/common/PageHeader';
import ProgressCard from '../components/progress/ProgressCard';
import NavigationTabs from '../components/common/NavigationTabs';
import Sidebar from '../components/common/Sidebar';
import PrescriptionModal from '../components/exercise/PrescriptionModal';
import PatientProgressReview from '../components/therapist/PatientProgressReview';
import AppointmentScheduler from '../components/appointments/AppointmentScheduler';
import PhysioReportsPanel from '../components/reports/PhysioReportsPanel';
import RegistrationApprovalPanel from '../components/registrations/RegistrationApprovalPanel';
import {
  getClinicianDashboard,
  getExercises,
  getTherapistAnalytics,
  getTherapistRegistrations,
} from '../api/client';
import { useAuth } from '../context/AuthContext';
import { getDefaultDashboardPage, isPhysioRole } from '../utils/roles';

function formatShortDate(isoString) {
  if (!isoString) return 'No sessions yet';
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return String(isoString);
  return d.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const PhysioDashboardPage = ({ onNavigate, initialTab = 'roster' }) => {
  const { user, isAuthenticated } = useAuth();
  const isAuthorizedPhysio = Boolean(isAuthenticated && isPhysioRole(user?.role));

  const [activeTab, setActiveTab] = useState(initialTab);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [metrics, setMetrics] = useState({
    active_patients_count: 0,
    average_compliance_rate: 0,
    kinematic_form_alerts_count: 0,
    weekly_review_hours: 0,
    total_sessions_count: 0,
    active_prescriptions_count: 0,
  });
  const [patients, setPatients] = useState([]);
  const [recentSessions, setRecentSessions] = useState([]);
  const [exercises, setExercises] = useState([]);
  const [analyticsPeriod, setAnalyticsPeriod] = useState('weekly');
  const [periodAnalytics, setPeriodAnalytics] = useState(null);
  const [pendingRegistrationsCount, setPendingRegistrationsCount] = useState(0);

  const [selectedPatientId, setSelectedPatientId] = useState(null);
  const [reviewRefreshToken, setReviewRefreshToken] = useState(0);

  const [modalOpen, setModalOpen] = useState(false);
  const [modalInitialPatientId, setModalInitialPatientId] = useState(null);
  const [modalEditingPrescription, setModalEditingPrescription] = useState(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [notificationBanner, setNotificationBanner] = useState(null);

  const showToast = (msg, type = 'success') => {
    setNotificationBanner({ msg, type });
    setTimeout(() => setNotificationBanner(null), 4000);
  };

  const fetchDashboardData = useCallback(async () => {
    if (!isAuthorizedPhysio) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [dashRes, exRes, analyticsRes, pendingRegRes] = await Promise.all([
        getClinicianDashboard(),
        getExercises().catch(() => ({ exercises: [] })),
        getTherapistAnalytics(analyticsPeriod).catch(() => null),
        getTherapistRegistrations({ statusFilter: 'pending' }).catch(() => null),
      ]);

      if (dashRes && dashRes.metrics) {
        setMetrics(dashRes.metrics);
        setPatients(dashRes.patients || []);
        setRecentSessions(dashRes.recent_sessions || []);
      }
      if (exRes && exRes.exercises) {
        setExercises(exRes.exercises);
      }
      if (pendingRegRes) {
        setPendingRegistrationsCount(
          Number(pendingRegRes.total ?? pendingRegRes.registrations?.length ?? 0)
        );
      }
      setPeriodAnalytics(analyticsRes);
    } catch (err) {
      setError(
        err?.message ||
          'Unable to load clinical roster. Please ensure the backend and MongoDB are running and you are logged in as a physiotherapist.'
      );
    } finally {
      setLoading(false);
    }
  }, [isAuthorizedPhysio, analyticsPeriod]);

  useEffect(() => {
    fetchDashboardData();
  }, [fetchDashboardData]);

  const handleOpenCreateModal = (patientId = null) => {
    setModalEditingPrescription(null);
    setModalInitialPatientId(patientId);
    setModalOpen(true);
  };

  const handleOpenEditModal = (assignment) => {
    setModalEditingPrescription(assignment);
    setModalInitialPatientId(assignment?.patient_id || null);
    setModalOpen(true);
  };

  const handlePrescriptionSaved = (savedAssignment, mode = 'created') => {
    const exName = savedAssignment?.exercise_name || 'Exercise routine';
    showToast(
      mode === 'updated'
        ? `Updated prescription for ${exName}.`
        : `Successfully prescribed ${exName}.`
    );
    fetchDashboardData();
    setReviewRefreshToken((n) => n + 1);
  };

  if (!isAuthorizedPhysio) {
    return (
      <div className="dashboard-layout">
        <Sidebar activePage={getDefaultDashboardPage(user?.role)} onNavigate={onNavigate} />
        <main className="dashboard-content">
          <Card style={{ maxWidth: 520, margin: '40px auto', textAlign: 'center', padding: 32 }}>
            <AlertCircleIcon size={36} style={{ color: 'var(--danger-text)', marginBottom: 12 }} />
            <h2 style={{ margin: '0 0 8px' }}>Physiotherapist Access Required</h2>
            <p style={{ color: 'var(--text-muted)', marginBottom: 20 }}>
              Only authenticated physiotherapists can access clinical patient rosters and prescriptions.
            </p>
            <Button
              variant="primary"
              onClick={() => onNavigate(isAuthenticated ? getDefaultDashboardPage(user?.role) : 'login')}
            >
              {isAuthenticated ? 'Go to My Dashboard' : 'Sign In'}
            </Button>
          </Card>
        </main>
      </div>
    );
  }

  const filteredPatients = patients.filter((p) => {
    const term = searchTerm.toLowerCase();
    return (
      p.name?.toLowerCase().includes(term) ||
      p.email?.toLowerCase().includes(term) ||
      p.condition?.toLowerCase().includes(term) ||
      p.stage?.toLowerCase().includes(term)
    );
  });

  return (
    <div className="dashboard-layout">
      <Sidebar
        activePage={
          activeTab === 'appointments'
            ? 'physio-appointments'
            : activeTab === 'reports'
            ? 'physio-reports'
            : 'physio-dashboard'
        }
        onNavigate={onNavigate}
      />

      <main className="dashboard-content">
        <PageHeader
          badge="Physiotherapist Portal • Live MongoDB"
          title="Physiotherapist Clinical Dashboard"
          description={`Signed in as ${user?.full_name || 'Physiotherapist'}. Review assigned patients, inspect session progress, and manage prescriptions.`}
          action={
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <Button variant="outline" size="md" icon={RefreshIcon} onClick={fetchDashboardData}>
                Refresh
              </Button>
              <Button
                variant="primary"
                size="md"
                icon={DumbbellIcon}
                disabled={patients.length === 0}
                onClick={() => handleOpenCreateModal(selectedPatientId)}
              >
                + Prescribe New Routine
              </Button>
            </div>
          }
        />

        {notificationBanner && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '0.5rem',
              padding: '0.875rem 1.25rem',
              marginBottom: '1.5rem',
              borderRadius: '8px',
              backgroundColor:
                notificationBanner.type === 'error'
                  ? 'var(--danger-bg, rgba(239, 68, 68, 0.1))'
                  : 'rgba(16, 185, 129, 0.12)',
              color: notificationBanner.type === 'error' ? 'var(--danger-text, #dc2626)' : '#059669',
              border: `1px solid ${
                notificationBanner.type === 'error'
                  ? 'var(--danger-border, rgba(239, 68, 68, 0.25))'
                  : 'rgba(16, 185, 129, 0.25)'
              }`,
              fontSize: '0.9rem',
            }}
          >
            {notificationBanner.type === 'error' ? (
              <AlertCircleIcon size={18} />
            ) : (
              <CheckCircleIcon size={18} />
            )}
            <span>{notificationBanner.msg}</span>
          </div>
        )}

        {/* Loading State */}
        {loading && (
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '3rem 1rem',
              gap: '1rem',
              color: 'var(--text-muted, #64748b)',
            }}
          >
            <div
              className="spinner"
              style={{
                width: 36,
                height: 36,
                border: '3px solid rgba(13, 148, 136, 0.1)',
                borderTopColor: 'var(--primary-color, #0d9488)',
                borderRadius: '50%',
                animation: 'spin 1s linear infinite',
              }}
            />
            <p style={{ margin: 0, fontSize: '0.95rem' }}>
              Loading physiotherapist dashboard and assigned patients...
            </p>
          </div>
        )}

        {/* Error State with Retry */}
        {!loading && error && (
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '2.5rem 1.5rem',
              marginBottom: '2rem',
              borderRadius: '12px',
              border: '1px solid rgba(239, 68, 68, 0.2)',
              backgroundColor: 'rgba(239, 68, 68, 0.05)',
              textAlign: 'center',
              gap: '1rem',
            }}
          >
            <div
              style={{
                width: 48,
                height: 48,
                borderRadius: '50%',
                backgroundColor: 'rgba(239, 68, 68, 0.1)',
                color: 'var(--danger-color, #ef4444)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <AlertCircleIcon size={24} />
            </div>
            <div>
              <h4 style={{ margin: '0 0 0.5rem 0', color: 'var(--text-main, #0f172a)' }}>
                Unable to Load Dashboard
              </h4>
              <p style={{ margin: 0, color: 'var(--text-muted, #64748b)', maxWidth: '520px', fontSize: '0.875rem' }}>
                {error}
              </p>
            </div>
            <Button variant="secondary" size="sm" icon={RefreshIcon} onClick={fetchDashboardData}>
              Retry Connection
            </Button>
          </div>
        )}

        {/* Selected Patient Progress Review & Prescription Manager */}
        {!loading && !error && selectedPatientId && (
          <PatientProgressReview
            patientId={selectedPatientId}
            onBack={() => setSelectedPatientId(null)}
            onOpenCreatePrescription={(pid) => handleOpenCreateModal(pid)}
            onOpenEditPrescription={(assignment) => handleOpenEditModal(assignment)}
            onNotify={showToast}
            refreshToken={reviewRefreshToken}
          />
        )}

        {/* Workspace Tabs + Content */}
        {!loading && !error && !selectedPatientId && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
            <NavigationTabs
              tabs={[
                { id: 'roster', label: 'Clinical Roster & Analytics', count: patients.length },
                { id: 'registrations', label: 'Pending Approvals', count: pendingRegistrationsCount },
                { id: 'appointments', label: 'Appointments' },
                { id: 'reports', label: 'Caseload Reports' },
              ]}
              activeTab={activeTab}
              onTabChange={setActiveTab}
            />

            {activeTab === 'registrations' ? (
              <RegistrationApprovalPanel
                roleMode="physio"
                onChanged={fetchDashboardData}
                onToast={showToast}
              />
            ) : activeTab === 'appointments' ? (
              <AppointmentScheduler
                roleMode="physio"
                patients={patients}
                onToast={showToast}
              />
            ) : activeTab === 'reports' ? (
              <PhysioReportsPanel
                onOpenPatientReview={(pid) => setSelectedPatientId(pid)}
                onToast={showToast}
              />
            ) : (
              <>
                {/* Clinical High-Level Metrics */}
            <div className="dashboard-grid">
              <div className="col-3">
                <ProgressCard
                  title="Assigned Patients"
                  value={String(metrics.active_patients_count || 0)}
                  unit="Patients"
                  trend={metrics.active_patients_count > 0 ? 'Active caseload' : 'No assigned patients'}
                  trendDirection="positive"
                  progressPercentage={Math.min(100, (metrics.active_patients_count / 10) * 100)}
                  icon={UserIcon}
                  subtitle="Assigned via clinic roster"
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Average Compliance"
                  value={String(metrics.average_compliance_rate || 0)}
                  unit="%"
                  trend={
                    metrics.average_compliance_rate >= 80
                      ? 'Meeting protocol target'
                      : metrics.active_patients_count > 0
                      ? 'Needs routine review'
                      : 'No data yet'
                  }
                  trendDirection={metrics.average_compliance_rate >= 80 ? 'positive' : 'negative'}
                  progressPercentage={metrics.average_compliance_rate || 0}
                  icon={CheckCircleIcon}
                  subtitle="Across assigned patients"
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Kinematic Form Alerts"
                  value={String(metrics.kinematic_form_alerts_count || 0)}
                  unit="Flagged"
                  trend={metrics.kinematic_form_alerts_count > 0 ? 'Accuracy < 75%' : 'No alerts triggered'}
                  trendDirection={metrics.kinematic_form_alerts_count > 0 ? 'negative' : 'positive'}
                  progressPercentage={Math.min(100, (metrics.kinematic_form_alerts_count || 0) * 20)}
                  icon={AlertCircleIcon}
                  subtitle="Patients needing form feedback"
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Logged Sessions"
                  value={String(metrics.total_sessions_count || 0)}
                  unit="Sessions"
                  trend={`${metrics.active_prescriptions_count || 0} active prescriptions`}
                  trendDirection="positive"
                  progressPercentage={Math.min(100, (metrics.total_sessions_count || 0) * 10)}
                  icon={ActivityIcon}
                  subtitle="Stored patient workouts"
                />
              </div>
            </div>

            {/* Assigned Patient Progress & Review Highlights */}
            {periodAnalytics && (
              <Card
                title={`Assigned Patient Analytics (${periodAnalytics.date_range_label})`}
                subtitle={`${periodAnalytics.patients_needing_review_count} assigned patient(s) flagged for progress review based on missed or incomplete routines`}
                action={
                  <NavigationTabs
                    tabs={[
                      { id: 'daily', label: 'Daily' },
                      { id: 'weekly', label: 'Weekly' },
                      { id: 'monthly', label: 'Monthly' },
                    ]}
                    activeTab={analyticsPeriod}
                    onTabChange={setAnalyticsPeriod}
                  />
                }
              >
                <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginBottom: 14, fontSize: '0.86rem' }}>
                  <span><strong>Active in Period:</strong> {periodAnalytics.active_patients_in_period}/{periodAnalytics.assigned_patients_count}</span>
                  <span><strong>Completed Sessions:</strong> {periodAnalytics.completed_sessions_count}</span>
                  <span><strong>Incomplete Sessions:</strong> {periodAnalytics.incomplete_sessions_count}</span>
                  <span><strong>Reps Completed:</strong> {periodAnalytics.total_reps_completed}</span>
                </div>
                {periodAnalytics.patients_attention?.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {periodAnalytics.patients_attention.map((item) => (
                      <div
                        key={item.patient_id}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 12,
                          padding: '10px 12px',
                          borderRadius: 8,
                          border: item.needs_review
                            ? '1px solid rgba(234, 179, 8, 0.45)'
                            : '1px solid var(--border-subtle)',
                          background: item.needs_review ? 'rgba(234, 179, 8, 0.08)' : 'var(--bg-subtle)',
                          flexWrap: 'wrap',
                        }}
                      >
                        <div>
                          <div style={{ fontWeight: 600 }}>
                            {item.patient_name}{' '}
                            <span className={`badge ${item.needs_review ? 'badge-warning' : 'badge-success'}`}>
                              {item.needs_review ? 'Needs Review' : 'Consistent'}
                            </span>
                          </div>
                          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 2 }}>
                            {item.needs_review
                              ? item.review_reasons.join(' • ')
                              : `${item.completed_sessions_count} completed • ${item.completed_reps_total} reps`}
                          </div>
                        </div>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setSelectedPatientId(item.patient_id)}
                        >
                          Open Review
                        </Button>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            )}

            {/* Assigned Patient Roster */}
            <Card
              title="Assigned Patient Roster"
              subtitle="Open a patient profile to inspect progress charts, session history, notes, and prescriptions"
              action={
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                  <input
                    type="text"
                    placeholder="Search patients or conditions..."
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    style={{
                      padding: '0.4rem 0.75rem',
                      borderRadius: '6px',
                      border: '1px solid var(--border-color, #cbd5e1)',
                      fontSize: '0.85rem',
                      width: '220px',
                    }}
                  />
                  <Button variant="ghost" size="sm" icon={RefreshIcon} onClick={fetchDashboardData}>
                    Refresh
                  </Button>
                </div>
              }
            >
              {patients.length === 0 ? (
                <div
                  style={{
                    padding: '3rem 1.5rem',
                    textAlign: 'center',
                    color: 'var(--text-muted, #64748b)',
                  }}
                >
                  <div
                    style={{
                      width: 54,
                      height: 54,
                      borderRadius: '50%',
                      backgroundColor: 'rgba(13, 148, 136, 0.1)',
                      color: 'var(--primary-color, #0d9488)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      margin: '0 auto 1rem auto',
                    }}
                  >
                    <UserIcon size={28} />
                  </div>
                  <h4 style={{ margin: '0 0 0.5rem 0', color: 'var(--text-main, #0f172a)' }}>
                    No Assigned Patients Found
                  </h4>
                  <p style={{ margin: 0, fontSize: '0.875rem', maxWidth: '440px', marginLeft: 'auto', marginRight: 'auto' }}>
                    There are currently no patients assigned to your physiotherapist profile. An administrator can assign patients to you from the Admin Dashboard.
                  </p>
                </div>
              ) : filteredPatients.length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No patients match &ldquo;{searchTerm}&rdquo;. Try another search term.
                </div>
              ) : (
                <div className="data-table-wrapper">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Patient Name</th>
                        <th>Profile &amp; Assignment</th>
                        <th>Sessions / Prescriptions</th>
                        <th>Compliance</th>
                        <th>AI Form Score</th>
                        <th>Status</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredPatients.map((p) => (
                        <tr key={p.id}>
                          <td>
                            <button
                              type="button"
                              onClick={() => setSelectedPatientId(p.id)}
                              style={{
                                background: 'none',
                                border: 'none',
                                padding: 0,
                                cursor: 'pointer',
                                textAlign: 'left',
                                fontWeight: 600,
                                color: 'var(--primary-700, #0369a1)',
                                fontSize: '0.94rem',
                              }}
                            >
                              {p.name}
                            </button>
                            {p.email && (
                              <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{p.email}</div>
                            )}
                          </td>
                          <td>
                            <div>{p.condition}</div>
                            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'capitalize' }}>
                              {p.stage} • {p.affected_side} side •{' '}
                              <span style={{ color: 'var(--success-dark, #059669)', fontWeight: 600 }}>
                                {p.assignment_status || 'Assigned'}
                              </span>
                            </div>
                          </td>
                          <td>
                            <div>
                              <strong>{p.total_sessions_count ?? p.recent_sessions_count ?? 0}</strong> sessions •{' '}
                              <strong>{p.active_assignments_count ?? 0}</strong> active
                            </div>
                            <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                              Last: {formatShortDate(p.last_session_at)}
                            </div>
                          </td>
                          <td>
                            <strong>{p.compliance}</strong>
                          </td>
                          <td>
                            <span className="badge badge-primary">{p.accuracy}</span>
                          </td>
                          <td>
                            <span
                              className={`badge ${
                                p.statusType === 'success'
                                  ? 'badge-success'
                                  : p.statusType === 'warning'
                                  ? 'badge-warning'
                                  : 'badge-neutral'
                              }`}
                            >
                              {p.status}
                            </span>
                          </td>
                          <td>
                            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => setSelectedPatientId(p.id)}
                              >
                                Review Progress
                              </Button>
                              <Button
                                variant="secondary"
                                size="sm"
                                onClick={() => handleOpenCreateModal(p.id)}
                              >
                                Prescribe
                              </Button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            {/* Recent Patient Activity & Rehabilitation Sessions */}
            <Card
              title="Recent Patient Activity & Rehabilitation Sessions"
              subtitle="Latest completed workouts across your assigned patients"
              badge={<CalendarIcon size={16} />}
            >
              {recentSessions.length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No recent rehabilitation sessions recorded by assigned patients yet.
                </div>
              ) : (
                <div className="data-table-wrapper">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Patient</th>
                        <th>Exercise</th>
                        <th>Volume</th>
                        <th>Form Accuracy</th>
                        <th>Peak Angle</th>
                        <th>Session Date</th>
                        <th>Profile</th>
                      </tr>
                    </thead>
                    <tbody>
                      {recentSessions.map((sess) => (
                        <tr key={sess.id}>
                          <td style={{ fontWeight: 600 }}>{sess.patient_name}</td>
                          <td>{sess.exercise_name}</td>
                          <td>
                            {sess.sets_completed} sets × {sess.reps_completed} reps
                          </td>
                          <td>
                            <span
                              className={`badge ${
                                sess.average_form_accuracy_pct == null
                                  ? 'badge-neutral'
                                  : sess.average_form_accuracy_pct >= 85
                                  ? 'badge-success'
                                  : sess.average_form_accuracy_pct >= 75
                                  ? 'badge-primary'
                                  : 'badge-warning'
                              }`}
                            >
                              {sess.average_form_accuracy_pct != null
                                ? `${sess.average_form_accuracy_pct}%`
                                : '—'}
                            </span>
                          </td>
                          <td>{sess.peak_angle_degrees != null ? `${sess.peak_angle_degrees}°` : '—'}</td>
                          <td>{formatShortDate(sess.created_at)}</td>
                          <td>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => setSelectedPatientId(sess.patient_id)}
                            >
                              Open Review
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
              </>
            )}
          </div>
        )}

        {/* Create / Edit Prescription Modal */}
        <PrescriptionModal
          isOpen={modalOpen}
          onClose={() => {
            setModalOpen(false);
            setModalEditingPrescription(null);
          }}
          patients={patients}
          exercises={exercises}
          initialPatientId={modalInitialPatientId}
          initialPrescription={modalEditingPrescription}
          onPrescriptionCreated={handlePrescriptionSaved}
        />
      </main>
    </div>
  );
};

export default PhysioDashboardPage;

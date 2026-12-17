import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIcon,
  AlertCircleIcon,
  BarChartIcon,
  CalendarIcon,
  CheckCircleIcon,
  DumbbellIcon,
  RefreshIcon,
  SparklesIcon,
  UserIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import ProgressCard from '../progress/ProgressCard';
import NavigationTabs from '../common/NavigationTabs';
import { LineChart, BarChart, CHART_COLORS } from '../progress/ProgressCharts';
import {
  downloadPatientProgressPdf,
  getPatientBillingSummary,
  getTherapistPatientProgress,
  saveTherapistPatientNote,
  updatePrescription,
} from '../../api/client';
import { formatMoney } from '../billing/BillingModals';
import { isExerciseActive } from '../../services/exerciseDefinitions';

function formatDateTime(isoString) {
  if (!isoString) return '—';
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return String(isoString);
  return d.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function statusBadgeClass(status) {
  switch (String(status || '').toLowerCase()) {
    case 'active':
      return 'badge-success';
    case 'paused':
      return 'badge-warning';
    default:
      return 'badge-neutral';
  }
}

const PatientProgressReview = ({
  patientId,
  onBack,
  onOpenCreatePrescription,
  onOpenEditPrescription,
  onNotify,
  refreshToken = 0,
}) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [detail, setDetail] = useState(null);
  const [period, setPeriod] = useState('weekly');
  const [downloadingPdf, setDownloadingPdf] = useState(false);

  const [togglingId, setTogglingId] = useState(null);
  const [noteDraft, setNoteDraft] = useState('');
  const [notifyPatient, setNotifyPatient] = useState(true);
  const [savingNote, setSavingNote] = useState(false);
  const [noteError, setNoteError] = useState(null);
  const [billingSummary, setBillingSummary] = useState(null);

  const fetchPatientDetail = useCallback(async () => {
    if (!patientId) return;
    setLoading(true);
    setError(null);
    try {
      const [res, billRes] = await Promise.all([
        getTherapistPatientProgress(patientId, period),
        getPatientBillingSummary(patientId).catch(() => null),
      ]);
      setDetail(res);
      setBillingSummary(billRes);
    } catch (err) {
      setError(
        err?.message ||
          'Unable to load assigned patient profile and progress history.'
      );
    } finally {
      setLoading(false);
    }
  }, [patientId, period]);

  const handleDownloadPdf = async () => {
    if (!patientId) return;
    setDownloadingPdf(true);
    try {
      const targetPeriod = period === 'all' ? 'weekly' : period;
      await downloadPatientProgressPdf(patientId, targetPeriod);
      if (onNotify) {
        onNotify('Downloaded patient progress PDF report.');
      }
    } catch (err) {
      if (onNotify) {
        onNotify(err?.message || 'Unable to download patient PDF report.', 'error');
      }
    } finally {
      setDownloadingPdf(false);
    }
  };

  useEffect(() => {
    fetchPatientDetail();
  }, [fetchPatientDetail, refreshToken]);

  const handleTogglePrescriptionStatus = async (assignment, nextStatus) => {
    if (!assignment?.id) return;
    setTogglingId(assignment.id);
    try {
      await updatePrescription(assignment.id, { status: nextStatus });
      if (onNotify) {
        onNotify(
          `${assignment.exercise_name || 'Prescription'} marked as ${nextStatus}.`
        );
      }
      await fetchPatientDetail();
    } catch (err) {
      if (onNotify) {
        onNotify(err?.message || 'Unable to update prescription status.', 'error');
      }
    } finally {
      setTogglingId(null);
    }
  };

  const handleSaveNote = async (e) => {
    e.preventDefault();
    setNoteError(null);
    const trimmed = noteDraft.trim();
    if (trimmed.length < 2) {
      setNoteError('Please enter at least 2 characters for the clinical note.');
      return;
    }

    setSavingNote(true);
    try {
      await saveTherapistPatientNote(patientId, {
        note: trimmed,
        send_notification: notifyPatient,
      });
      setNoteDraft('');
      if (onNotify) {
        onNotify(
          notifyPatient
            ? 'Clinical note saved and sent to patient.'
            : 'Clinical note saved to patient profile.'
        );
      }
      await fetchPatientDetail();
    } catch (err) {
      setNoteError(err?.message || 'Unable to save clinical note.');
    } finally {
      setSavingNote(false);
    }
  };

  const patient = detail?.patient;
  const summary = detail?.summary;
  const qualityTrend = detail?.quality_trend || [];
  const repsTrend = detail?.reps_trend || [];
  const exerciseBreakdown = detail?.exercise_breakdown || [];
  const sessions = detail?.sessions || [];
  const prescriptions = detail?.prescriptions || [];
  const feedbackNotes = detail?.feedback_notes || [];

  // Hide the three cleared indicators on the Physiotherapist Progress Review screen
  // without altering backend records or Patient Progress Dashboard data.
  const filteredReviewReasons = (detail?.review_reasons || []).filter((reason) => {
    const lower = String(reason || '').toLowerCase();
    return !lower.includes('incomplete') && !lower.includes('missed') && !lower.includes('scheduled day');
  });
  const filteredNotices = (detail?.unavailable_notices || []).filter((notice) => {
    const lower = String(notice || '').toLowerCase();
    return (
      !lower.includes('incomplete') &&
      !lower.includes('missed') &&
      !lower.includes('scheduled day') &&
      !lower.includes('excluded from quality averages')
    );
  });

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <Button variant="outline" size="sm" onClick={onBack}>
          ← Back to Assigned Roster
        </Button>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <Button variant="ghost" size="sm" icon={RefreshIcon} onClick={fetchPatientDetail}>
            Refresh Patient Data
          </Button>
          {patient && (
            <Button
              variant="outline"
              size="sm"
              disabled={downloadingPdf}
              onClick={handleDownloadPdf}
            >
              {downloadingPdf ? 'Generating PDF...' : 'Download PDF Report'}
            </Button>
          )}
          {patient && (
            <Button
              variant="primary"
              size="sm"
              icon={DumbbellIcon}
              onClick={() => onOpenCreatePrescription(patient.id)}
            >
              + New Prescription
            </Button>
          )}
        </div>
      </div>

      <NavigationTabs
        tabs={[
          { id: 'daily', label: 'Daily (24h)' },
          { id: 'weekly', label: 'Weekly (7d)' },
          { id: 'monthly', label: 'Monthly (30d)' },
          { id: 'all', label: 'All Time' },
        ]}
        activeTab={period}
        onTabChange={setPeriod}
      />

      {loading && (
        <Card>
          <div style={{ padding: '2.5rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Loading patient profile, session history, charts, and prescriptions...
          </div>
        </Card>
      )}

      {!loading && error && (
        <Card>
          <div style={{ padding: '2rem', textAlign: 'center' }}>
            <AlertCircleIcon size={28} style={{ color: 'var(--danger-text)', marginBottom: 8 }} />
            <h4 style={{ margin: '0 0 8px' }}>Unable to Load Patient Review</h4>
            <p style={{ color: 'var(--text-muted)', marginBottom: 16 }}>{error}</p>
            <Button variant="secondary" size="sm" icon={RefreshIcon} onClick={fetchPatientDetail}>
              Retry
            </Button>
          </div>
        </Card>
      )}

      {!loading && !error && patient && (
        <>
          {/* Profile Overview Banner */}
          <Card
            title={patient.name}
            subtitle={patient.email || 'Assigned Rehabilitation Patient'}
            badge={<span className="badge badge-success">{patient.assignment_status || 'Assigned'}</span>}
          >
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 16 }}>
              <div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Condition / Protocol</div>
                <div style={{ fontWeight: 600, marginTop: 2 }}>{patient.condition}</div>
              </div>
              <div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Protocol Stage</div>
                <div style={{ fontWeight: 600, marginTop: 2 }}>{patient.stage}</div>
              </div>
              <div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Affected Side</div>
                <div style={{ fontWeight: 600, marginTop: 2, textTransform: 'capitalize' }}>
                  {patient.affected_side || 'right'}
                </div>
              </div>
              <div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>ROM Baseline → Goal</div>
                <div style={{ fontWeight: 600, marginTop: 2 }}>
                  {patient.baseline_rom_degrees != null ? `${patient.baseline_rom_degrees}°` : '—'}
                  {' → '}
                  {patient.target_rom_degrees != null ? `${patient.target_rom_degrees}°` : '—'}
                </div>
              </div>
              <div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Clinical Status</div>
                <div style={{ marginTop: 2 }}>
                  <span
                    className={`badge ${
                      patient.statusType === 'success'
                        ? 'badge-success'
                        : patient.statusType === 'warning'
                        ? 'badge-warning'
                        : 'badge-neutral'
                    }`}
                  >
                    {patient.status}
                  </span>
                </div>
              </div>
            </div>
          </Card>

          {/* Data Availability & Filtered Review Callouts */}
          {(filteredReviewReasons.length > 0 || filteredNotices.length > 0) && (
            <Card style={{ background: filteredReviewReasons.length > 0 ? 'rgba(234, 179, 8, 0.08)' : 'var(--bg-subtle)' }}>
              {filteredReviewReasons.length > 0 && (
                <div style={{ fontWeight: 700, marginBottom: filteredNotices.length > 0 ? 6 : 0 }}>
                  Progress Review Highlight: {filteredReviewReasons.join(' • ')}
                </div>
              )}
              {filteredNotices.length > 0 && (
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                  {filteredNotices.map((n, idx) => (
                    <li key={idx}>{n}</li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          {/* Real Performance KPI Cards */}
          <div className="dashboard-grid">
            <div className="col-3">
              <ProgressCard
                title="Completed Sessions"
                value={String(summary?.completed_sessions_count ?? summary?.session_count ?? 0)}
                unit={detail?.date_range_label || 'Total'}
                trend={`${summary?.active_streak_days ?? 0}d streak`}
                trendDirection="positive"
                progressPercentage={Math.min(100, (summary?.completed_sessions_count ?? summary?.session_count ?? 0) * 10)}
                icon={CalendarIcon}
                subtitle={`Consistency: ${summary?.consistency_pct != null ? `${summary.consistency_pct}%` : 'Unavailable'}`}
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Repetitions Volume"
                value={String(summary?.total_reps_completed ?? 0)}
                unit={summary?.prescribed_reps_total > 0 ? `/ ${summary.prescribed_reps_total} Rx` : 'Reps'}
                trend={`${summary?.total_sets_completed ?? 0} sets logged`}
                trendDirection="positive"
                progressPercentage={
                  summary?.prescribed_reps_total > 0
                    ? Math.min(100, (summary.total_reps_completed / summary.prescribed_reps_total) * 100)
                    : Math.min(100, (summary?.total_reps_completed ?? 0) / 2)
                }
                icon={DumbbellIcon}
                subtitle="Prescribed vs. completed volume"
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Measured Form Quality"
                value={
                  summary?.measured_form_accuracy_pct != null
                    ? String(summary.measured_form_accuracy_pct)
                    : '--'
                }
                unit={summary?.measured_form_accuracy_pct != null ? '%' : 'Unavailable'}
                trend={
                  summary?.measured_form_accuracy_pct == null
                    ? 'No scored quality data'
                    : summary.measured_form_accuracy_pct >= 85
                    ? 'Strong movement control'
                    : 'Review posture cues'
                }
                trendDirection={
                  summary?.measured_form_accuracy_pct != null && summary.measured_form_accuracy_pct < 75
                    ? 'negative'
                    : 'positive'
                }
                progressPercentage={summary?.measured_form_accuracy_pct ?? 0}
                icon={CheckCircleIcon}
                subtitle="Kinematic form quality"
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Peak Joint Angle"
                value={summary?.peak_angle_degrees != null ? String(summary.peak_angle_degrees) : '--'}
                unit={summary?.peak_angle_degrees != null ? '°' : 'Unavailable'}
                trend={`Active prescriptions: ${
                  prescriptions.filter((p) => {
                    const activeCatalog =
                      typeof p.exercise_is_active === 'boolean'
                        ? p.exercise_is_active
                        : isExerciseActive(p.exercise_slug);
                    return p.status === 'active' && activeCatalog;
                  }).length
                }`}
                trendDirection="positive"
                progressPercentage={summary?.overall_score ?? 0}
                icon={ActivityIcon}
                subtitle="Stored peak ROM in period"
              />
            </div>
          </div>

          {/* Real Data Charts */}
          <div className="dashboard-grid">
            <div className="col-6">
              <Card
                title="Form Accuracy Trend"
                subtitle="Actual per-session form quality (%)"
                badge={<BarChartIcon size={16} />}
              >
                <LineChart
                  data={qualityTrend}
                  label="Form Accuracy (%)"
                  color={CHART_COLORS.primary}
                  unit="%"
                />
              </Card>
            </div>
            <div className="col-6">
              <Card
                title="Repetitions Over Time"
                subtitle="Completed reps per stored session"
                badge={<ActivityIcon size={16} />}
              >
                <BarChart data={repsTrend} color={CHART_COLORS.teal} />
              </Card>
            </div>
          </div>

          {/* Exercise Prescription Management */}
          <Card
            title="Exercise Prescriptions"
            subtitle="Create, edit, activate, or deactivate routines for this patient"
            action={
              <Button
                variant="primary"
                size="sm"
                icon={DumbbellIcon}
                onClick={() => onOpenCreatePrescription(patient.id)}
              >
                + Add Prescription
              </Button>
            }
          >
            {prescriptions.length === 0 ? (
              <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                No prescriptions configured for this patient yet. Click &ldquo;+ Add Prescription&rdquo; to assign one.
              </div>
            ) : (
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Exercise</th>
                      <th>Side</th>
                      <th>Target Volume</th>
                      <th>Schedule</th>
                      <th>Target ROM</th>
                      <th>Status</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {prescriptions.map((asgn) => {
                      const isActive = asgn.status === 'active';
                      const isCatalogActive =
                        typeof asgn.exercise_is_active === 'boolean'
                          ? asgn.exercise_is_active
                          : isExerciseActive(asgn.exercise_slug);
                      const isBusy = togglingId === asgn.id;
                      return (
                        <tr key={asgn.id}>
                          <td>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                              <span style={{ fontWeight: 600 }}>{asgn.exercise_name || asgn.exercise_id}</span>
                              {!isCatalogActive && (
                                <span className="badge badge-neutral">Inactive Exercise</span>
                              )}
                            </div>
                            {asgn.custom_instructions && (
                              <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', maxWidth: 260 }}>
                                {asgn.custom_instructions}
                              </div>
                            )}
                          </td>
                          <td style={{ textTransform: 'capitalize' }}>
                            {asgn.affected_side || patient.affected_side || 'right'}
                          </td>
                          <td>
                            {asgn.prescribed_sets} sets × {asgn.prescribed_reps} reps
                          </td>
                          <td>
                            <div>{asgn.frequency_per_week}× / week</div>
                            <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                              {asgn.start_date ? String(asgn.start_date).slice(0, 10) : '—'}
                              {asgn.end_date ? ` → ${String(asgn.end_date).slice(0, 10)}` : ''}
                            </div>
                          </td>
                          <td>
                            {asgn.target_rom_degrees != null ? `${asgn.target_rom_degrees}°` : '—'}
                          </td>
                          <td>
                            <span className={`badge ${statusBadgeClass(asgn.status)}`}>
                              {asgn.status}
                            </span>
                          </td>
                          <td>
                            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                              <Button
                                variant="outline"
                                size="sm"
                                disabled={isBusy}
                                onClick={() => onOpenEditPrescription(asgn)}
                              >
                                Edit
                              </Button>
                              {isActive ? (
                                <>
                                  <Button
                                    variant="secondary"
                                    size="sm"
                                    disabled={isBusy}
                                    onClick={() => handleTogglePrescriptionStatus(asgn, 'paused')}
                                  >
                                    {isBusy ? 'Updating...' : 'Pause'}
                                  </Button>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    disabled={isBusy}
                                    onClick={() => handleTogglePrescriptionStatus(asgn, 'completed')}
                                  >
                                    Complete
                                  </Button>
                                </>
                              ) : asgn.status === 'paused' ? (
                                <>
                                  <Button
                                    variant="primary"
                                    size="sm"
                                    disabled={isBusy || !isCatalogActive}
                                    title={!isCatalogActive ? 'Cannot resume an inactive exercise; click Edit to assign an active shoulder exercise.' : undefined}
                                    onClick={() => handleTogglePrescriptionStatus(asgn, 'active')}
                                  >
                                    {isBusy ? 'Updating...' : 'Resume'}
                                  </Button>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    disabled={isBusy}
                                    onClick={() => handleTogglePrescriptionStatus(asgn, 'completed')}
                                  >
                                    Complete
                                  </Button>
                                </>
                              ) : (
                                <Button
                                  variant="primary"
                                  size="sm"
                                  disabled={isBusy || !isCatalogActive}
                                  title={!isCatalogActive ? 'Cannot reactivate an inactive exercise; click Edit to assign an active shoulder exercise.' : undefined}
                                  onClick={() => handleTogglePrescriptionStatus(asgn, 'active')}
                                >
                                  {isBusy ? 'Updating...' : 'Reactivate'}
                                </Button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {/* Per-Exercise Breakdown + Session History */}
          {exerciseBreakdown.length > 0 && (
            <Card title="Per-Exercise Performance Breakdown" subtitle="Aggregated across stored sessions">
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Exercise</th>
                      <th>Sessions</th>
                      <th>Total Reps</th>
                      <th>Avg Accuracy</th>
                      <th>Best Accuracy</th>
                      <th>Peak Angle</th>
                      <th>Last Performed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {exerciseBreakdown.map((ex) => (
                      <tr key={ex.exercise_name}>
                        <td style={{ fontWeight: 600 }}>{ex.exercise_name}</td>
                        <td>{ex.session_count}</td>
                        <td>{ex.total_reps}</td>
                        <td>{ex.measured_form_accuracy_pct != null ? `${ex.measured_form_accuracy_pct}%` : 'Unavailable'}</td>
                        <td>{(ex.measured_quality_count ?? 0) > 0 && ex.best_form_accuracy_pct != null ? `${ex.best_form_accuracy_pct}%` : 'Unavailable'}</td>
                        <td>{ex.peak_angle_degrees != null ? `${ex.peak_angle_degrees}°` : 'Unavailable'}</td>
                        <td>{formatDateTime(ex.last_performed)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          <Card
            title="Rehabilitation Session History"
            subtitle="Complete stored session logs and AI performance metrics"
          >
            {sessions.length === 0 ? (
              <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                No rehabilitation sessions have been logged by this patient yet.
              </div>
            ) : (
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Session Date</th>
                      <th>Exercise</th>
                      <th>Sets × Reps</th>
                      <th>Form Accuracy</th>
                      <th>Peak Angle</th>
                      <th>Performance</th>
                      <th>Session Notes / Flags</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sessions.map((s) => (
                      <tr key={s.id}>
                        <td>{formatDateTime(s.created_at)}</td>
                        <td style={{ fontWeight: 600 }}>{s.exercise_name}</td>
                        <td>
                          {s.sets_completed} × {s.reps_completed} reps
                        </td>
                        <td>
                          <strong>
                            {s.average_form_accuracy_pct != null ? `${s.average_form_accuracy_pct}%` : '—'}
                          </strong>
                        </td>
                        <td>{s.peak_angle_degrees != null ? `${s.peak_angle_degrees}°` : '—'}</td>
                        <td>
                          <span
                            className={`badge ${
                              s.average_form_accuracy_pct == null
                                ? 'badge-neutral'
                                : s.average_form_accuracy_pct >= 85
                                ? 'badge-success'
                                : s.average_form_accuracy_pct >= 70
                                ? 'badge-primary'
                                : 'badge-warning'
                            }`}
                          >
                            {s.performance_label}
                          </span>
                        </td>
                        <td style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                          {s.notes || (s.compensation_flags?.length ? s.compensation_flags.join(', ') : '—')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {/* Physiotherapist Notes & Clinical Feedback */}
          <div className="dashboard-grid">
            <div className="col-6">
              <Card
                title="Previous Physiotherapist Notes & Feedback"
                subtitle="Stored profile notes, prescription guidance, and clinical messages"
              >
                {feedbackNotes.length === 0 ? (
                  <div style={{ padding: '1.5rem 0', color: 'var(--text-muted)', fontSize: '0.88rem' }}>
                    No previous physiotherapist notes recorded for this patient yet.
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                    {feedbackNotes.map((item) => (
                      <div
                        key={item.id}
                        style={{
                          padding: 12,
                          borderRadius: 'var(--radius-md)',
                          background: 'var(--bg-subtle, #f8fafc)',
                          border: '1px solid var(--border-subtle, #e2e8f0)',
                        }}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 4 }}>
                          <strong style={{ fontSize: '0.85rem' }}>{item.title}</strong>
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                            {formatDateTime(item.created_at)}
                          </span>
                        </div>
                        <p style={{ margin: 0, fontSize: '0.88rem', color: 'var(--text-body)' }}>{item.note}</p>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>

            <div className="col-6">
              <Card
                title="Add Clinical Note / Feedback"
                subtitle="Save note to patient profile and notify patient"
                badge={<SparklesIcon size={16} />}
              >
                <form onSubmit={handleSaveNote} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  {noteError && (
                    <div
                      style={{
                        padding: '8px 12px',
                        borderRadius: 6,
                        background: 'var(--danger-bg)',
                        color: 'var(--danger-text)',
                        fontSize: '0.85rem',
                      }}
                    >
                      {noteError}
                    </div>
                  )}
                  <textarea
                    rows={4}
                    className="form-input"
                    value={noteDraft}
                    onChange={(e) => setNoteDraft(e.target.value)}
                    placeholder="Enter clinical progress note, posture cues, or progression guidance..."
                    disabled={savingNote}
                  />
                  <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.85rem' }}>
                    <input
                      type="checkbox"
                      checked={notifyPatient}
                      onChange={(e) => setNotifyPatient(e.target.checked)}
                    />
                    Also deliver as a clinical feedback notification to {patient.name}
                  </label>
                  <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                    <Button type="submit" variant="primary" size="sm" disabled={savingNote}>
                      {savingNote ? 'Saving Note...' : 'Save Clinical Note'}
                    </Button>
                  </div>
                </form>
              </Card>
            </div>
          </div>

          {/* Read-Only Assigned Patient Billing Summary (Phase 21) */}
          <Card
            title="Patient Billing Summary (Read-Only)"
            subtitle="Invoices and payments remain managed by Clinic Administration"
          >
            {billingSummary ? (
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))',
                  gap: 12,
                  fontSize: '0.88rem',
                }}
              >
                <div>Total Billed<br /><strong>{formatMoney(billingSummary.total_billed)}</strong></div>
                <div>Total Paid<br /><strong>{formatMoney(billingSummary.total_paid)}</strong></div>
                <div>Outstanding Balance<br /><strong>{formatMoney(billingSummary.outstanding_balance)}</strong></div>
                <div>Open Invoices<br /><strong>{billingSummary.pending_invoices_count} of {billingSummary.invoice_count}</strong></div>
              </div>
            ) : (
              <div style={{ color: 'var(--text-muted)', fontSize: '0.86rem' }}>
                No billing summary available for this patient.
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
};

export default PatientProgressReview;

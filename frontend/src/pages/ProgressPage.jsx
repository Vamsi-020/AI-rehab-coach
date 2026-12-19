/**
 * ProgressPage — Phase 15
 *
 * Patient-facing analytics dashboard. Wired to the live Phase 15 backend
 * endpoints (/progress/analytics, /progress/history, /progress/exercises).
 *
 * Features:
 *  - Summary metric cards (sessions, reps, avg quality, streak)
 *  - Movement quality trend chart (pure SVG line chart)
 *  - Reps-per-session bar chart (pure SVG)
 *  - Exercise selector / filter
 *  - Per-exercise breakdown table
 *  - Session history table (paginated)
 *  - Loading skeleton state
 *  - Error state with retry
 *  - Empty state when no sessions exist
 *
 * Disclaimer: All metrics are application-defined performance indicators.
 * They do NOT constitute medical diagnoses or clinical recovery scores.
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIcon,
  BarChartIcon,
  CalendarIcon,
  CheckCircleIcon,
  RefreshIcon,
  SparklesIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import Card from '../components/common/Card';
import PageHeader from '../components/common/PageHeader';
import ProgressCard from '../components/progress/ProgressCard';
import NavigationTabs from '../components/common/NavigationTabs';
import { LineChart, BarChart, CHART_COLORS as C } from '../components/progress/ProgressCharts';
import Sidebar from '../components/common/Sidebar';
import {
  downloadMyProgressPdf,
  getMyAnalytics,
  getMyHistory,
  getPatientReports,
} from '../api/client';
import { getAppointmentStatusBadge, formatAppointmentType } from '../components/appointments/AppointmentScheduler';
import { syncOfflineSessions } from '../services/sessionController';
import { useAuth } from '../context/AuthContext';

// ─── Helpers ──────────────────────────────────────────────────────────────────

function fmtDate(isoString) {
  if (!isoString) return '—';
  const d = new Date(isoString);
  const now = new Date();
  const diff = Math.floor((now - d) / 86400000);
  if (diff === 0) return `Today ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
  if (diff === 1) return `Yesterday`;
  if (diff < 7) return `${diff}d ago`;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function qualityColor(score) {
  if (score >= 90) return C.success;
  if (score >= 75) return C.primary;
  if (score >= 60) return C.warning;
  return C.danger;
}

function qualityLabel(score) {
  if (score >= 90) return 'Excellent';
  if (score >= 75) return 'Good';
  if (score >= 60) return 'Fair';
  return 'Needs Work';
}

// ─── Skeleton ─────────────────────────────────────────────────────────────────

function Skeleton({ h = 140, borderRadius = 12 }) {
  return (
    <div
      style={{
        height: h,
        borderRadius,
        background: 'linear-gradient(90deg, #f1f5f9 25%, #e2e8f0 50%, #f1f5f9 75%)',
        backgroundSize: '200% 100%',
        animation: 'shimmer 1.4s infinite',
      }}
    />
  );
}

// ─── Empty State ──────────────────────────────────────────────────────────────

function EmptyState({ onNavigate }) {
  return (
    <Card>
      <div style={{ textAlign: 'center', padding: '56px 24px' }}>
        <div style={{ fontSize: '3.5rem', marginBottom: 16 }}>📊</div>
        <h3 style={{ margin: '0 0 8px', color: 'var(--text-main)' }}>No sessions logged yet</h3>
        <p style={{ color: 'var(--text-muted)', maxWidth: 420, margin: '0 auto 24px' }}>
          Complete your first exercise session to start tracking your performance here.
          Your session history, movement quality, and repetition data will appear automatically.
        </p>
        <Button
          variant="primary"
          size="md"
          icon={ActivityIcon}
          onClick={() => onNavigate?.('exercises')}
        >
          Browse Exercises
        </Button>
      </div>
    </Card>
  );
}

// ─── Error State ──────────────────────────────────────────────────────────────

function ErrorState({ message, onRetry }) {
  return (
    <Card>
      <div style={{ textAlign: 'center', padding: '40px 24px' }}>
        <div style={{ fontSize: '2.5rem', marginBottom: 12 }}>⚠️</div>
        <h3 style={{ margin: '0 0 8px', color: 'var(--text-main)' }}>Could not load progress data</h3>
        <p style={{ color: 'var(--text-muted)', marginBottom: 20 }}>{message}</p>
        <Button variant="outline" size="sm" icon={RefreshIcon} onClick={onRetry}>
          Try Again
        </Button>
      </div>
    </Card>
  );
}

// ─── Main component ───────────────────────────────────────────────────────────

const SEEDED_EXERCISE_FILTERS = [
  'All Exercises',
  'Shoulder Abduction (Scapular Plane)',
  'Shoulder External Rotation',
];

const PERIOD_TABS = [
  { id: 'daily', label: 'Daily (24h)' },
  { id: 'weekly', label: 'Weekly (7d)' },
  { id: 'monthly', label: 'Monthly (30d)' },
  { id: 'all', label: 'All Time' },
];

function formatDurationLabel(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  if (mins >= 60) {
    const hrs = Math.floor(mins / 60);
    return `${hrs}h ${mins % 60}m`;
  }
  return `${mins}m ${secs}s`;
}

const ProgressPage = ({ onNavigate }) => {
  const { isAuthenticated } = useAuth();

  // ── State ──
  const [period, setPeriod] = useState('weekly');
  const [analytics, setAnalytics] = useState(null);
  const [history, setHistory] = useState(null);
  const [loadingAnalytics, setLoadingAnalytics] = useState(true);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [errorAnalytics, setErrorAnalytics] = useState(null);
  const [errorHistory, setErrorHistory] = useState(null);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [pdfError, setPdfError] = useState(null);
  const [patientApptReport, setPatientApptReport] = useState(null);

  const [exerciseFilter, setExerciseFilter] = useState('All Exercises');
  const [historyPage, setHistoryPage] = useState(1);
  const [retryKey, setRetryKey] = useState(0);

  const cancelledRef = useRef(false);

  // ── Sync pending offline sessions & fetch analytics ──
  useEffect(() => {
    if (!isAuthenticated) {
      setLoadingAnalytics(false);
      setErrorAnalytics('Please log in to view your progress.');
      return;
    }

    cancelledRef.current = false;
    setLoadingAnalytics(true);
    setErrorAnalytics(null);

    syncOfflineSessions({ isAuthenticated })
      .catch(() => ({ syncedCount: 0 }))
      .then(() => Promise.all([
        getMyAnalytics(period),
        getPatientReports({ period }).catch(() => null),
      ]))
      .then(([data, fullReport]) => {
        if (!cancelledRef.current) {
          setAnalytics(data);
          if (fullReport) setPatientApptReport(fullReport);
          setLoadingAnalytics(false);
        }
      })
      .catch((err) => { if (!cancelledRef.current) { setErrorAnalytics(err.message || 'Failed to load analytics.'); setLoadingAnalytics(false); } });

    return () => { cancelledRef.current = true; };
  }, [isAuthenticated, period, retryKey]);

  useEffect(() => {
    if (!isAuthenticated || typeof window === 'undefined') return undefined;
    const handleOnline = () => {
      syncOfflineSessions({ isAuthenticated }).then((res) => {
        if (res?.syncedCount > 0) {
          setRetryKey((k) => k + 1);
        }
      });
    };
    window.addEventListener('online', handleOnline);
    return () => window.removeEventListener('online', handleOnline);
  }, [isAuthenticated]);

  // ── Fetch history ──
  useEffect(() => {
    if (!isAuthenticated) { setLoadingHistory(false); return; }

    cancelledRef.current = false;
    setLoadingHistory(true);
    setErrorHistory(null);

    const ex = exerciseFilter !== 'All Exercises' ? exerciseFilter : null;
    getMyHistory({ page: historyPage, pageSize: 10, exercise: ex })
      .then((data) => { if (!cancelledRef.current) { setHistory(data); setLoadingHistory(false); } })
      .catch((err) => { if (!cancelledRef.current) { setErrorHistory(err.message || 'Failed to load history.'); setLoadingHistory(false); } });

    return () => { cancelledRef.current = true; };
  }, [isAuthenticated, exerciseFilter, historyPage, retryKey]);

  const handleRetry = useCallback(() => {
    setRetryKey((k) => k + 1);
    setHistoryPage(1);
  }, []);

  const handleFilterChange = (ex) => {
    setExerciseFilter(ex);
    setHistoryPage(1);
  };

  const handleDownloadPdf = async () => {
    setDownloadingPdf(true);
    setPdfError(null);
    try {
      const targetPeriod = period === 'all' ? 'monthly' : period;
      await downloadMyProgressPdf(targetPeriod);
    } catch (err) {
      setPdfError(err?.message || 'Unable to generate PDF report right now.');
    } finally {
      setDownloadingPdf(false);
    }
  };

  // ── Loading ──
  if (loadingAnalytics) {
    return (
      <div className="dashboard-layout">
        <Sidebar activePage="progress" onNavigate={onNavigate} role="patient" />
        <main className="dashboard-content">
          <PageHeader badge="Loading…" title="Progress & Analytics" description="Fetching your session data…" />
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 16, marginBottom: 28 }}>
            {[1, 2, 3, 4].map((i) => <Skeleton key={i} h={130} />)}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, marginBottom: 28 }}>
            <Skeleton h={200} />
            <Skeleton h={200} />
          </div>
          <Skeleton h={300} />
        </main>
      </div>
    );
  }

  // ── Error (analytics) ──
  if (errorAnalytics && !analytics) {
    return (
      <div className="dashboard-layout">
        <Sidebar activePage="progress" onNavigate={onNavigate} role="patient" />
        <main className="dashboard-content">
          <PageHeader badge="Error" title="Progress & Analytics" description="" />
          <ErrorState message={errorAnalytics} onRetry={handleRetry} />
        </main>
      </div>
    );
  }

  const a = analytics;

  // ── Empty state only when all-time history is completely empty ──
  if (a && a.session_count === 0 && period === 'all' && (a.prescribed_reps_total ?? 0) === 0) {
    return (
      <div className="dashboard-layout">
        <Sidebar activePage="progress" onNavigate={onNavigate} role="patient" />
        <main className="dashboard-content">
          <PageHeader
            badge="No Sessions Yet"
            title="Progress & Analytics"
            description="Your performance data will appear here once you complete sessions."
          />
          <EmptyState onNavigate={onNavigate} />
        </main>
      </div>
    );
  }

  // ── Main view ──
  const totalPages = history ? Math.ceil(history.total / 10) : 1;
  const exerciseFilterOptions = Array.from(
    new Set([
      ...SEEDED_EXERCISE_FILTERS,
      ...((a?.exercise_breakdown || []).map((ex) => ex.exercise_name).filter(Boolean)),
    ])
  );
  const hasMeasuredQuality = a?.measured_form_accuracy_pct != null;
  const hasPrescribed = (a?.prescribed_reps_total ?? 0) > 0;

  return (
    <div className="dashboard-layout">
      <Sidebar activePage="progress" onNavigate={onNavigate} role="patient" />

      <main className="dashboard-content">
        <PageHeader
          badge={`Analytics • ${a?.date_range_label || 'Weekly'}`}
          title="Progress & Analytics"
          description="Session performance metrics computed from your stored workout history and prescriptions. Not a medical assessment."
          action={
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Button variant="outline" size="sm" icon={RefreshIcon} onClick={handleRetry}>
                Refresh
              </Button>
              <Button
                variant="primary"
                size="sm"
                disabled={downloadingPdf}
                onClick={handleDownloadPdf}
              >
                {downloadingPdf ? 'Generating PDF...' : 'Download PDF Report'}
              </Button>
            </div>
          }
        />

        <div style={{ marginBottom: 20 }}>
          <NavigationTabs
            tabs={PERIOD_TABS}
            activeTab={period}
            onTabChange={(nextPeriod) => setPeriod(nextPeriod)}
          />
        </div>

        {pdfError && (
          <div style={{ marginBottom: 16, padding: '10px 14px', borderRadius: 8, background: 'var(--danger-bg)', color: 'var(--danger-text)', fontSize: '0.86rem' }}>
            {pdfError}
          </div>
        )}

        {a?.unavailable_notices?.length > 0 && (
          <Card style={{ marginBottom: 20, background: 'var(--bg-subtle)' }}>
            <div style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--text-main)', marginBottom: 6 }}>
              Data Availability &amp; Routine Notes
            </div>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: '0.82rem', color: 'var(--text-muted)', lineHeight: 1.5 }}>
              {a.unavailable_notices.map((notice, idx) => (
                <li key={idx}>{notice}</li>
              ))}
            </ul>
          </Card>
        )}

        {/* ── Summary Cards ── */}
        <div className="dashboard-grid" style={{ marginBottom: 28 }}>
          <div className="col-3">
            <ProgressCard
              title="Completed Sessions"
              value={String(a?.completed_sessions_count ?? a?.session_count ?? 0)}
              unit="Sessions"
              trend={
                (a?.incomplete_sessions_count ?? 0) > 0
                  ? `${a.incomplete_sessions_count} incomplete / ${a?.missed_routines_count ?? 0} missed days`
                  : `${a?.active_streak_days ?? 0}-day active streak`
              }
              trendDirection="positive"
              progressPercentage={Math.min(100, (a?.session_count ?? 0) * 10)}
              icon={CheckCircleIcon}
              subtitle={`Duration: ${formatDurationLabel(a?.total_duration_seconds ?? 0)}`}
            />
          </div>
          <div className="col-3">
            <ProgressCard
              title="Repetitions Volume"
              value={String(a?.total_reps_completed ?? 0)}
              unit={hasPrescribed ? `/ ${a.prescribed_reps_total} Rx` : 'Reps'}
              trend={
                hasPrescribed
                  ? `${a?.reps_completion_pct ?? 0}% of prescribed target`
                  : `Across ${a?.total_sets_completed ?? 0} sets`
              }
              trendDirection="positive"
              progressPercentage={Math.min(100, a?.reps_completion_pct ?? ((a?.total_reps_completed ?? 0) / 5))}
              icon={ActivityIcon}
              subtitle={`${a?.total_sets_completed ?? 0} sets logged`}
            />
          </div>
          <div className="col-3">
            <ProgressCard
              title="Movement Quality"
              value={hasMeasuredQuality ? String(Math.round(a.measured_form_accuracy_pct)) : '--'}
              unit={hasMeasuredQuality ? '%' : 'Unavailable'}
              trend={
                hasMeasuredQuality
                  ? `${qualityLabel(a.measured_form_accuracy_pct)} (${a?.measured_quality_sessions_count ?? 0} scored)`
                  : 'No scored sessions in period'
              }
              trendDirection={hasMeasuredQuality && a.measured_form_accuracy_pct >= 75 ? 'positive' : 'neutral'}
              progressPercentage={hasMeasuredQuality ? Math.round(a.measured_form_accuracy_pct) : 0}
              icon={SparklesIcon}
              subtitle="Measured quality mean"
            />
          </div>
          <div className="col-3">
            <ProgressCard
              title="Consistency & Angle"
              value={a?.consistency_pct != null ? String(Math.round(a.consistency_pct)) : '--'}
              unit={a?.consistency_pct != null ? '%' : 'N/A'}
              trend={
                a?.peak_angle_degrees != null
                  ? `Peak joint angle: ${a.peak_angle_degrees}°`
                  : 'Peak joint angle: Unavailable'
              }
              trendDirection="positive"
              progressPercentage={a?.consistency_pct != null ? Math.round(a.consistency_pct) : 0}
              icon={BarChartIcon}
              subtitle={`Missed scheduled days: ${a?.missed_routines_count ?? 0}`}
            />
          </div>
        </div>

        {/* ── Trend Charts ── */}
        <div className="dashboard-grid" style={{ marginBottom: 28 }}>
          <div className="col-6">
            <Card
              title="Movement Quality Over Time"
              subtitle="Form accuracy percentage per session (application-defined)"
            >
              <LineChart
                data={a?.quality_trend ?? []}
                label="Quality %"
                color={C.primary}
                unit="%"
              />
            </Card>
          </div>
          <div className="col-6">
            <Card
              title="Repetitions Per Session"
              subtitle="Number of reps completed each session"
            >
              <BarChart
                data={a?.reps_trend ?? []}
                color={C.teal}
                unit=""
              />
            </Card>
          </div>
        </div>

        {/* ── Exercise Breakdown ── */}
        {a?.exercise_breakdown?.length > 0 && (
          <Card
            title="Exercise Performance Breakdown"
            subtitle="Per-exercise performance metrics from your session history"
            style={{ marginBottom: 28 }}
          >
            <div style={{ overflowX: 'auto' }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Exercise</th>
                    <th>Status</th>
                    <th>Sessions (Inc.)</th>
                    <th>Sets</th>
                    <th>Reps / Target</th>
                    <th>Duration</th>
                    <th>Measured Quality</th>
                    <th>Peak Angle</th>
                    <th>Last Performed</th>
                  </tr>
                </thead>
                <tbody>
                  {a.exercise_breakdown.map((ex) => {
                    const hasExAcc = ex.measured_form_accuracy_pct != null;
                    return (
                      <tr key={ex.exercise_name}>
                        <td style={{ fontWeight: 600 }}>{ex.exercise_name}</td>
                        <td>
                          <span className={`badge ${ex.is_active === false ? 'badge-neutral' : 'badge-success'}`}>
                            {ex.is_active === false ? 'Historical (Inactive)' : 'Active'}
                          </span>
                        </td>
                        <td>
                          {ex.completed_sessions_count ?? ex.session_count}
                          {(ex.incomplete_sessions_count ?? 0) > 0 ? ` (+${ex.incomplete_sessions_count} partial)` : ''}
                        </td>
                        <td>{ex.total_sets ?? 0}</td>
                        <td>
                          {ex.total_reps}
                          {ex.prescribed_reps_total ? ` / ${ex.prescribed_reps_total}` : ''}
                        </td>
                        <td>{formatDurationLabel(ex.total_duration_seconds ?? 0)}</td>
                        <td>
                          {hasExAcc ? (
                            <span
                              className="badge"
                              style={{
                                background: qualityColor(ex.measured_form_accuracy_pct) + '22',
                                color: qualityColor(ex.measured_form_accuracy_pct),
                                border: `1px solid ${qualityColor(ex.measured_form_accuracy_pct)}44`,
                              }}
                            >
                              {Math.round(ex.measured_form_accuracy_pct)}%
                            </span>
                          ) : (
                            <span className="badge badge-neutral">Unavailable</span>
                          )}
                        </td>
                        <td>{ex.peak_angle_degrees != null ? `${ex.peak_angle_degrees}°` : 'Unavailable'}</td>
                        <td style={{ color: C.muted, fontSize: '0.85rem' }}>{fmtDate(ex.last_performed)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        )}

        {/* ── Session History ── */}
        <Card
          title="Session History"
          subtitle="Complete record of your exercise sessions"
          action={
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {exerciseFilterOptions.map((ex) => (
                <button
                  key={ex}
                  onClick={() => handleFilterChange(ex)}
                  style={{
                    padding: '4px 12px',
                    borderRadius: 20,
                    border: `1px solid ${exerciseFilter === ex ? C.primary : C.border}`,
                    background: exerciseFilter === ex ? C.primary : 'transparent',
                    color: exerciseFilter === ex ? '#fff' : C.muted,
                    fontSize: '0.78rem',
                    fontWeight: exerciseFilter === ex ? 600 : 400,
                    cursor: 'pointer',
                    transition: 'all 0.15s',
                  }}
                >
                  {ex}
                </button>
              ))}
            </div>
          }
        >
          {loadingHistory ? (
            <Skeleton h={180} borderRadius={8} />
          ) : errorHistory ? (
            <div style={{ padding: '20px 0', textAlign: 'center', color: C.muted }}>
              <p>{errorHistory}</p>
              <Button variant="outline" size="sm" onClick={handleRetry}>Retry</Button>
            </div>
          ) : !history || !Array.isArray(history.sessions) || history.sessions.length === 0 ? (
            <div style={{ padding: '32px 0', textAlign: 'center', color: C.muted }}>
              {exerciseFilter !== 'All Exercises'
                ? `No sessions found for "${exerciseFilter}". Try a different filter.`
                : 'No sessions logged yet. Complete your first exercise to see history here.'}
            </div>
          ) : (
            <>
              <div style={{ overflowX: 'auto' }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Exercise</th>
                      <th>Sets × Reps</th>
                      <th>Movement Quality</th>
                      <th>Peak Angle</th>
                      <th>Performance</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.sessions.map((s) => (
                      <tr key={s.id}>
                        <td style={{ fontWeight: 500, whiteSpace: 'nowrap' }}>{fmtDate(s.created_at)}</td>
                        <td>{s.exercise_name}</td>
                        <td>{s.sets_completed} × {s.reps_completed}</td>
                        <td>
                          <span
                            className="badge"
                            style={{
                              background: s.performance_label === 'Unavailable'
                                ? 'rgba(148, 163, 184, 0.18)'
                                : qualityColor(s.average_form_accuracy_pct) + '22',
                              color: s.performance_label === 'Unavailable'
                                ? C.muted
                                : qualityColor(s.average_form_accuracy_pct),
                              border: `1px solid ${
                                s.performance_label === 'Unavailable'
                                  ? C.border
                                  : qualityColor(s.average_form_accuracy_pct) + '44'
                              }`,
                            }}
                          >
                            {s.performance_label === 'Unavailable'
                              ? '--'
                              : `${Math.round(s.average_form_accuracy_pct)}%`}
                          </span>
                        </td>
                        <td style={{ fontWeight: 600 }}>
                          {s.peak_angle_degrees ? `${s.peak_angle_degrees}°` : '—'}
                        </td>
                        <td>
                          <span
                            className="badge"
                            style={{
                              background: s.performance_label === 'Excellent' ? '#ecfdf5' : '#f0f9ff',
                              color: s.performance_label === 'Excellent' ? C.success : C.primary,
                              border: `1px solid ${s.performance_label === 'Excellent' ? '#a7f3d0' : '#bae6fd'}`,
                            }}
                          >
                            {s.performance_label}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Pagination */}
              {totalPages > 1 && (
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 16, paddingTop: 16, borderTop: `1px solid ${C.border}` }}>
                  <span style={{ fontSize: '0.82rem', color: C.muted }}>
                    Page {historyPage} of {totalPages} • {history.total} total sessions
                  </span>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={historyPage <= 1}
                      onClick={() => setHistoryPage((p) => Math.max(1, p - 1))}
                    >
                      ← Previous
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={historyPage >= totalPages}
                      onClick={() => setHistoryPage((p) => Math.min(totalPages, p + 1))}
                    >
                      Next →
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </Card>

        {/* Patient Appointment History Summary (Phase 23) */}
        {patientApptReport && (
          <Card
            title="My Appointment History"
            subtitle={`Total: ${patientApptReport.appointment_summary?.total ?? 0} • Upcoming: ${patientApptReport.appointment_summary?.upcoming_count ?? 0} • Completed: ${patientApptReport.appointment_summary?.completed_count ?? 0} • Cancelled: ${patientApptReport.appointment_summary?.cancelled_count ?? 0}`}
            badge={<CalendarIcon size={16} />}
          >
            {(patientApptReport.appointments || []).length === 0 ? (
              <div style={{ padding: '1rem', textAlign: 'center', color: C.muted, fontSize: '0.86rem' }}>
                No appointments recorded yet.
              </div>
            ) : (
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
                    {patientApptReport.appointments.slice(0, 10).map((ap) => (
                      <tr key={ap.id}>
                        <td style={{ whiteSpace: 'nowrap' }}>{ap.appointment_date} • {ap.start_time}–{ap.end_time}</td>
                        <td>{ap.therapist_name}</td>
                        <td>{formatAppointmentType(ap.appointment_type)} — {ap.reason}</td>
                        <td>{getAppointmentStatusBadge(ap.status)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        )}

        {/* Disclaimer */}
        <p style={{ fontSize: '0.73rem', color: C.muted, marginTop: 24, textAlign: 'center', maxWidth: 640, margin: '24px auto 0' }}>
          {a?.disclaimer || 'Application-defined performance metrics. Not a medical diagnosis or clinical recovery score.'}
        </p>
      </main>
    </div>
  );
};

export default ProgressPage;

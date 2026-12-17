import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIcon,
  CalendarIcon,
  CheckCircleIcon,
  RefreshIcon,
  UserIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import NavigationTabs from '../common/NavigationTabs';
import ProgressCard from '../progress/ProgressCard';
import { BarChart, LineChart, CHART_COLORS } from '../progress/ProgressCharts';
import {
  downloadTherapistPatientPdfReport,
  getTherapistReports,
} from '../../api/client';

const PhysioReportsPanel = ({ onOpenPatientReview, onToast }) => {
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [granularity, setGranularity] = useState('monthly');

  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [exportingId, setExportingId] = useState(null);

  const loadReports = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getTherapistReports({
        dateFrom: dateFrom || null,
        dateTo: dateTo || null,
        granularity,
      });
      setReport(res);
    } catch (err) {
      setError(err?.message || 'Unable to load caseload reports.');
    } finally {
      setLoading(false);
    }
  }, [dateFrom, dateTo, granularity]);

  useEffect(() => {
    loadReports();
  }, [loadReports]);

  const handleExportPatientPdf = async (patientId, patientName) => {
    setExportingId(patientId);
    try {
      await downloadTherapistPatientPdfReport(patientId, 'weekly');
      onToast?.(`Downloaded PDF report for ${patientName}.`);
    } catch (err) {
      onToast?.(err?.message || 'Unable to export patient PDF.', 'error');
    } finally {
      setExportingId(null);
    }
  };

  const sessionTrend = useMemo(
    () =>
      (report?.period_trends || []).map((t) => ({
        date: t.period_label,
        value: t.sessions_count,
      })),
    [report]
  );

  const repsTrend = useMemo(
    () =>
      (report?.period_trends || []).map((t) => ({
        date: t.period_label,
        value: t.completed_reps,
      })),
    [report]
  );

  const appts = report?.appointment_summary;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      <Card
        title="Physiotherapist Caseload Reports & PDF Exports"
        subtitle="Assigned patient adherence, ROM, repetition volume, and appointment summaries"
        action={
          <Button variant="outline" size="sm" icon={RefreshIcon} onClick={loadReports}>
            Refresh
          </Button>
        }
      >
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <div>
              <label className="form-label" htmlFor="pt-rep-from" style={{ fontSize: '0.76rem' }}>From Date</label>
              <input
                id="pt-rep-from"
                type="date"
                className="form-input"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                style={{ width: 155, padding: '6px 10px', fontSize: '0.84rem' }}
              />
            </div>
            <div>
              <label className="form-label" htmlFor="pt-rep-to" style={{ fontSize: '0.76rem' }}>To Date</label>
              <input
                id="pt-rep-to"
                type="date"
                className="form-input"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                style={{ width: 155, padding: '6px 10px', fontSize: '0.84rem' }}
              />
            </div>
            {(dateFrom || dateTo) && (
              <Button variant="ghost" size="sm" onClick={() => { setDateFrom(''); setDateTo(''); }}>
                Clear Dates
              </Button>
            )}
          </div>

          <NavigationTabs
            tabs={[
              { id: 'monthly', label: 'Monthly' },
              { id: 'yearly', label: 'Yearly' },
            ]}
            activeTab={granularity}
            onTabChange={setGranularity}
          />
        </div>
      </Card>

      {loading ? (
        <Card>
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Loading caseload report data...
          </div>
        </Card>
      ) : error ? (
        <Card>
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--danger-text)' }}>
            {error}
          </div>
        </Card>
      ) : (
        <>
          <div className="dashboard-grid">
            <div className="col-3">
              <ProgressCard
                title="Assigned Patients"
                value={String(report?.assigned_patients_count ?? 0)}
                unit="Caseload"
                trend={`${report?.active_prescriptions_count ?? 0} active prescriptions`}
                trendDirection="positive"
                icon={UserIcon}
                subtitle="Strictly assigned to you"
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Sessions in Period"
                value={String(report?.total_sessions_in_period ?? 0)}
                unit="Sessions"
                trend={`${report?.completed_sessions_in_period ?? 0} completed`}
                trendDirection="positive"
                icon={ActivityIcon}
                subtitle="Stored assigned-patient workouts"
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="My Appointments"
                value={String(appts?.total ?? 0)}
                unit="Booked"
                trend={`${appts?.completed_count ?? 0} completed • ${appts?.cancelled_count ?? 0} cancelled`}
                trendDirection="neutral"
                icon={CalendarIcon}
                subtitle={`${appts?.no_show_count ?? 0} no-show`}
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Upcoming Visits"
                value={String(appts?.upcoming_count ?? 0)}
                unit="Scheduled"
                trend={`${appts?.confirmed_count ?? 0} confirmed`}
                trendDirection="positive"
                icon={CheckCircleIcon}
                subtitle="Active clinician schedule"
              />
            </div>
          </div>

          <div className="dashboard-grid">
            <div className="col-6">
              <Card title="Caseload Sessions Trend" subtitle={`${granularity} session volume`}>
                <BarChart data={sessionTrend} color={CHART_COLORS.primary} />
              </Card>
            </div>
            <div className="col-6">
              <Card title="Repetitions Volume Trend" subtitle={`${granularity} total reps across assigned patients`}>
                <LineChart data={repsTrend} label="Reps Completed" color={CHART_COLORS.teal} />
              </Card>
            </div>
          </div>

          <Card
            title="Assigned Patient Progress & PDF Exports"
            subtitle="Export authorized PDF reports strictly for patients assigned to your clinical roster"
          >
            {(report?.patient_reports || []).length === 0 ? (
              <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                No assigned patients in your caseload yet.
              </div>
            ) : (
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Patient</th>
                      <th>Condition / Stage</th>
                      <th>Adherence</th>
                      <th>Sessions (Reps)</th>
                      <th>Avg Accuracy / Peak ROM</th>
                      <th>Appointments</th>
                      <th>Exports &amp; Review</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.patient_reports.map((row) => (
                      <tr key={row.patient_id}>
                        <td style={{ fontWeight: 600 }}>{row.patient_name}</td>
                        <td>
                          <div>{row.condition}</div>
                          <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{row.stage}</div>
                        </td>
                        <td>{Math.round(row.adherence_pct)}%</td>
                        <td>{row.sessions_count} ({row.total_reps} reps)</td>
                        <td>
                          {row.avg_accuracy_pct != null ? `${row.avg_accuracy_pct}%` : 'Unavailable'}
                          {' / '}
                          {row.peak_angle_degrees != null ? `${row.peak_angle_degrees}°` : 'Unavailable'}
                        </td>
                        <td>{row.appointments_count}</td>
                        <td>
                          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                            <Button
                              variant="primary"
                              size="sm"
                              disabled={exportingId === row.patient_id}
                              onClick={() => handleExportPatientPdf(row.patient_id, row.patient_name)}
                            >
                              {exportingId === row.patient_id ? 'PDF...' : 'Export PDF'}
                            </Button>
                            {onOpenPatientReview && (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => onOpenPatientReview(row.patient_id)}
                              >
                                Review
                              </Button>
                            )}
                          </div>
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
  );
};

export default PhysioReportsPanel;

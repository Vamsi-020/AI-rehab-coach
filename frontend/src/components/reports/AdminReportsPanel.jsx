import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIcon,
  BarChartIcon,
  CalendarIcon,
  CreditCardIcon,
  RefreshIcon,
  StethoscopeIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import NavigationTabs from '../common/NavigationTabs';
import ProgressCard from '../progress/ProgressCard';
import { BarChart, LineChart, CHART_COLORS } from '../progress/ProgressCharts';
import {
  downloadAdminReportCsv,
  downloadAdminReportPdf,
  downloadAdminReportXlsx,
  getAdminReports,
} from '../../api/client';
import { formatMoney } from '../billing/BillingModals';

const AdminReportsPanel = ({ onToast }) => {
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [granularity, setGranularity] = useState('monthly');
  const [activeSection, setActiveSection] = useState('overview'); // overview | patients | physios | exercises

  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [exporting, setExporting] = useState(null);

  const loadReports = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getAdminReports({
        dateFrom: dateFrom || null,
        dateTo: dateTo || null,
        granularity,
      });
      setReport(res);
    } catch (err) {
      setError(err?.message || 'Unable to load clinic reports.');
    } finally {
      setLoading(false);
    }
  }, [dateFrom, dateTo, granularity]);

  useEffect(() => {
    loadReports();
  }, [loadReports]);

  const handleExport = async (kind, section = 'summary') => {
    setExporting(`${kind}-${section}`);
    try {
      if (kind === 'pdf') {
        await downloadAdminReportPdf({ dateFrom: dateFrom || null, dateTo: dateTo || null, granularity });
        onToast?.('Downloaded Admin Clinic PDF Report.');
      } else if (kind === 'xlsx') {
        await downloadAdminReportXlsx({ dateFrom: dateFrom || null, dateTo: dateTo || null, granularity });
        onToast?.('Downloaded Multi-Sheet Excel (.xlsx) Clinic Report.');
      } else {
        await downloadAdminReportCsv({ section, dateFrom: dateFrom || null, dateTo: dateTo || null, granularity });
        onToast?.(`Exported ${section} CSV report.`);
      }
    } catch (err) {
      onToast?.(err?.message || 'Export failed.', 'error');
    } finally {
      setExporting(null);
    }
  };

  const sessionChartData = useMemo(
    () =>
      (report?.period_comparisons || []).map((c) => ({
        date: c.period_label,
        value: c.sessions_count,
      })),
    [report]
  );

  const revenueChartData = useMemo(
    () =>
      (report?.period_comparisons || []).map((c) => ({
        date: c.period_label,
        value: c.collected_revenue,
      })),
    [report]
  );

  const ov = report?.clinic_overview;
  const ap = report?.appointment_stats;
  const bill = report?.billing_summary;
  const cur = bill?.currency || 'USD';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* Filter & Export Controls */}
      <Card
        title="Clinic Reports & Multi-Format Exports"
        subtitle="Real MongoDB KPIs across patients, physiotherapists, appointments, billing, and rehabilitation exercises"
        action={
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Button variant="outline" size="sm" icon={RefreshIcon} onClick={loadReports}>
              Refresh
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={Boolean(exporting) || !report}
              onClick={() => handleExport('csv', 'summary')}
            >
              {exporting === 'csv-summary' ? 'Exporting...' : 'Export CSV'}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(exporting) || !report}
              onClick={() => handleExport('xlsx')}
            >
              {exporting === 'xlsx-summary' ? 'Building XLSX...' : 'Export Excel (.xlsx)'}
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={Boolean(exporting) || !report}
              onClick={() => handleExport('pdf')}
            >
              {exporting === 'pdf-summary' ? 'Generating PDF...' : 'Export PDF'}
            </Button>
          </div>
        }
      >
        <div
          style={{
            display: 'flex',
            gap: 12,
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <div>
              <label className="form-label" htmlFor="rep-from" style={{ fontSize: '0.76rem' }}>
                From Date
              </label>
              <input
                id="rep-from"
                type="date"
                className="form-input"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                style={{ width: 155, padding: '6px 10px', fontSize: '0.84rem' }}
              />
            </div>
            <div>
              <label className="form-label" htmlFor="rep-to" style={{ fontSize: '0.76rem' }}>
                To Date
              </label>
              <input
                id="rep-to"
                type="date"
                className="form-input"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                style={{ width: 155, padding: '6px 10px', fontSize: '0.84rem' }}
              />
            </div>
            {(dateFrom || dateTo) && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setDateFrom('');
                  setDateTo('');
                }}
              >
                Clear Dates
              </Button>
            )}
          </div>

          <NavigationTabs
            tabs={[
              { id: 'monthly', label: 'Monthly Comparison' },
              { id: 'yearly', label: 'Yearly Comparison' },
            ]}
            activeTab={granularity}
            onTabChange={setGranularity}
          />
        </div>
      </Card>

      {loading ? (
        <Card>
          <div style={{ padding: '2.5rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Compiling clinic reports from MongoDB records...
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
          {/* KPI Summary Grid */}
          <div className="dashboard-grid">
            <div className="col-3">
              <ProgressCard
                title="Patient Registrations"
                value={String(ov?.total_patients ?? 0)}
                unit="Patients"
                trend={`${ov?.new_patients_in_period ?? 0} in range • ${ov?.active_patients ?? 0} active`}
                trendDirection="positive"
                icon={ActivityIcon}
                subtitle={`${ov?.total_users ?? 0} total clinic accounts`}
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Physiotherapists"
                value={String(ov?.active_physiotherapists ?? 0)}
                unit="Active"
                trend={`${ov?.active_prescriptions ?? 0} active prescriptions`}
                trendDirection="positive"
                icon={StethoscopeIcon}
                subtitle={`${ov?.total_physiotherapists ?? 0} total clinicians`}
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Appointments"
                value={String(ap?.total ?? 0)}
                unit="Visits"
                trend={`${ap?.completed_count ?? 0} completed • ${ap?.cancelled_count ?? 0} cancelled • ${ap?.no_show_count ?? 0} no-show`}
                trendDirection="neutral"
                icon={CalendarIcon}
                subtitle={`${ap?.scheduled_count ?? 0} scheduled • ${ap?.confirmed_count ?? 0} confirmed`}
              />
            </div>
            <div className="col-3">
              <ProgressCard
                title="Billing & Revenue"
                value={formatMoney(bill?.total_revenue ?? 0, cur)}
                unit={cur}
                trend={`Paid: ${formatMoney(bill?.total_paid ?? 0, cur)} • Due: ${formatMoney(bill?.outstanding_balance ?? 0, cur)}`}
                trendDirection="positive"
                icon={CreditCardIcon}
                subtitle={`${bill?.pending_payments_count ?? 0} pending invoices`}
              />
            </div>
          </div>

          {/* Charts */}
          <div className="dashboard-grid">
            <div className="col-6">
              <Card
                title="Rehabilitation Sessions Over Time"
                subtitle={`${granularity === 'yearly' ? 'Yearly' : 'Monthly'} stored session trend`}
                badge={<BarChartIcon size={16} />}
              >
                <BarChart data={sessionChartData} color={CHART_COLORS.primary} />
              </Card>
            </div>
            <div className="col-6">
              <Card
                title="Collected Clinic Revenue Over Time"
                subtitle={`${granularity === 'yearly' ? 'Yearly' : 'Monthly'} payment receipts (${cur})`}
                badge={<CreditCardIcon size={16} />}
              >
                <LineChart
                  data={revenueChartData}
                  label={`Collected (${cur})`}
                  color={CHART_COLORS.success}
                  unit={` ${cur}`}
                />
              </Card>
            </div>
          </div>

          {/* Breakdown Section Tabs */}
          <Card
            title="Detailed Breakdown Tables"
            subtitle="Inspect real database breakdowns or export individual CSV datasets"
            action={
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <Button variant="outline" size="sm" onClick={() => handleExport('csv', 'patients')}>
                  Patients CSV
                </Button>
                <Button variant="outline" size="sm" onClick={() => handleExport('csv', 'physiotherapists')}>
                  Physios CSV
                </Button>
                <Button variant="outline" size="sm" onClick={() => handleExport('csv', 'exercises')}>
                  Exercises CSV
                </Button>
              </div>
            }
          >
            <NavigationTabs
              tabs={[
                { id: 'overview', label: 'Period Comparison', count: (report?.period_comparisons || []).length },
                { id: 'patients', label: 'Patient Activity', count: (report?.patient_activity || []).length },
                { id: 'physios', label: 'Physio Workload', count: (report?.physio_workload || []).length },
                { id: 'exercises', label: 'Exercise Analytics', count: (report?.exercise_usage || []).length },
              ]}
              activeTab={activeSection}
              onTabChange={setActiveSection}
            />

            {activeSection === 'overview' && (
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Period</th>
                      <th>New Patients</th>
                      <th>Rehab Sessions</th>
                      <th>Appointments</th>
                      <th>Billed Revenue</th>
                      <th>Collected Revenue</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report?.period_comparisons || []).length === 0 ? (
                      <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-muted)' }}>No records in range.</td></tr>
                    ) : (
                      report.period_comparisons.map((row) => (
                        <tr key={row.period_label}>
                          <td style={{ fontWeight: 600 }}>{row.period_label}</td>
                          <td>{row.new_patients}</td>
                          <td>{row.sessions_count}</td>
                          <td>{row.appointments_count}</td>
                          <td>{formatMoney(row.billed_revenue, cur)}</td>
                          <td style={{ fontWeight: 600 }}>{formatMoney(row.collected_revenue, cur)}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {activeSection === 'patients' && (
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Patient</th>
                      <th>Registered</th>
                      <th>Assigned Physiotherapist</th>
                      <th>Status</th>
                      <th>Sessions (Completed)</th>
                      <th>Total Reps</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report?.patient_activity || []).map((p) => (
                      <tr key={p.patient_id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{p.patient_name}</div>
                          {p.patient_email && <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{p.patient_email}</div>}
                        </td>
                        <td>{p.registered_at || '—'}</td>
                        <td>{p.assigned_therapist_name || 'Unassigned'}</td>
                        <td>
                          <span className={`badge ${p.is_active ? 'badge-success' : 'badge-neutral'}`}>
                            {p.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        <td>{p.sessions_in_period} ({p.completed_sessions})</td>
                        <td>{p.total_reps}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {activeSection === 'physios' && (
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Physiotherapist</th>
                      <th>Assigned Patients</th>
                      <th>Active Rx</th>
                      <th>Appointments (Completed)</th>
                      <th>Sessions Supervised</th>
                      <th>Avg Form Accuracy</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report?.physio_workload || []).map((pw) => (
                      <tr key={pw.therapist_id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{pw.therapist_name}</div>
                          {pw.specialty && <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{pw.specialty}</div>}
                        </td>
                        <td>{pw.assigned_patients_count}</td>
                        <td>{pw.active_prescriptions_count}</td>
                        <td>{pw.appointments_count} ({pw.completed_appointments})</td>
                        <td>{pw.sessions_supervised}</td>
                        <td>{pw.avg_patient_accuracy_pct != null ? `${pw.avg_patient_accuracy_pct}%` : 'Unavailable'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {activeSection === 'exercises' && (
              <div className="data-table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Exercise</th>
                      <th>Status</th>
                      <th>Total Sessions</th>
                      <th>Completed / Incomplete</th>
                      <th>Total Reps</th>
                      <th>Avg Form Accuracy</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(report?.exercise_usage || []).map((ex) => (
                      <tr key={ex.exercise_slug}>
                        <td style={{ fontWeight: 600 }}>{ex.exercise_name}</td>
                        <td>
                          <span className={`badge ${ex.is_active ? 'badge-success' : 'badge-neutral'}`}>
                            {ex.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        <td>{ex.total_sessions}</td>
                        <td>{ex.completed_sessions} / {ex.incomplete_sessions}</td>
                        <td>{ex.total_reps}</td>
                        <td>{ex.avg_form_accuracy_pct != null ? `${ex.avg_form_accuracy_pct}%` : 'Unavailable'}</td>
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

export default AdminReportsPanel;

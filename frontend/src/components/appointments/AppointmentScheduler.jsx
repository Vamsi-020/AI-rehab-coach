import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircleIcon,
  CalendarIcon,
  CheckCircleIcon,
  RefreshIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import ProgressCard from '../progress/ProgressCard';
import {
  AppointmentCancelModal,
  AppointmentFormModal,
} from './AppointmentModals';
import {
  getAppointments,
  getClinicProfile,
  updateAppointmentStatus,
} from '../../api/client';

export const STATUS_META = {
  scheduled: { label: 'Scheduled', cls: 'badge-primary' },
  confirmed: { label: 'Confirmed', cls: 'badge-success' },
  rescheduled: { label: 'Rescheduled', cls: 'badge-warning' },
  completed: { label: 'Completed', cls: 'badge-success' },
  cancelled: { label: 'Cancelled', cls: 'badge-danger' },
  no_show: { label: 'No-show', cls: 'badge-neutral' },
};

const VIEW_MODES = [
  { id: 'daily', label: 'Daily View' },
  { id: 'weekly', label: 'Weekly View' },
  { id: 'monthly', label: 'Monthly View' },
  { id: 'list', label: 'List View' },
];

const WEEKDAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function toIsoDate(d) {
  const yr = d.getFullYear();
  const mo = String(d.getMonth() + 1).padStart(2, '0');
  const dy = String(d.getDate()).padStart(2, '0');
  return `${yr}-${mo}-${dy}`;
}

function parseIsoLocal(isoStr) {
  const [y, m, d] = String(isoStr || '').split('-').map(Number);
  if (!y || !m || !d) return new Date();
  return new Date(y, m - 1, d);
}

function getMondayOfWeek(anchorDateStr) {
  const d = parseIsoLocal(anchorDateStr);
  const day = d.getDay(); // 0=Sun..6=Sat
  const diff = day === 0 ? -6 : 1 - day;
  d.setDate(d.getDate() + diff);
  return d;
}

function buildWeekDays(anchorDateStr) {
  const mon = getMondayOfWeek(anchorDateStr);
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(mon);
    d.setDate(mon.getDate() + i);
    return {
      iso: toIsoDate(d),
      label: d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' }),
    };
  });
}

function buildMonthGrid(anchorDateStr) {
  const d = parseIsoLocal(anchorDateStr);
  const year = d.getFullYear();
  const month = d.getMonth();
  const firstOfMonth = new Date(year, month, 1);
  const firstWeekday = (firstOfMonth.getDay() + 6) % 7; // Mon=0..Sun=6
  const startGrid = new Date(year, month, 1 - firstWeekday);
  return Array.from({ length: 42 }, (_, idx) => {
    const cellDate = new Date(startGrid);
    cellDate.setDate(startGrid.getDate() + idx);
    return {
      iso: toIsoDate(cellDate),
      dayNum: cellDate.getDate(),
      inMonth: cellDate.getMonth() === month,
    };
  });
}

export function formatAppointmentType(type) {
  return String(type || 'rehab_session')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function getAppointmentStatusBadge(status) {
  const meta = STATUS_META[String(status || 'scheduled').toLowerCase()] || STATUS_META.scheduled;
  return <span className={`badge ${meta.cls}`}>{meta.label}</span>;
}

const AppointmentScheduler = ({
  roleMode = 'admin', // 'admin' | 'physio'
  patients = [],
  therapists = [],
  clinicSettings = null,
  onToast,
  refreshTrigger = 0,
}) => {
  const todayIso = toIsoDate(new Date());
  const [loadedClinicProfile, setLoadedClinicProfile] = useState(clinicSettings);

  useEffect(() => {
    if (clinicSettings) {
      setLoadedClinicProfile(clinicSettings);
      return;
    }
    let cancelled = false;
    getClinicProfile()
      .then((res) => {
        if (!cancelled && res) setLoadedClinicProfile(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [clinicSettings]);

  const effectiveClinic = clinicSettings || loadedClinicProfile;

  const [viewMode, setViewMode] = useState('weekly');
  const [anchorDate, setAnchorDate] = useState(todayIso);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [dateFilter, setDateFilter] = useState('');

  const [appointments, setAppointments] = useState([]);
  const [stats, setStats] = useState({
    total: 0,
    today_count: 0,
    upcoming_count: 0,
    scheduled_count: 0,
    confirmed_count: 0,
    rescheduled_count: 0,
    completed_count: 0,
    cancelled_count: 0,
    no_show_count: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busyId, setBusyId] = useState(null);

  const [formModalState, setFormModalState] = useState(null); // { mode, appointment }
  const [cancelTarget, setCancelTarget] = useState(null);

  const fetchAppointments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getAppointments({
        search: searchTerm || null,
        statusFilter: statusFilter === 'all' ? null : statusFilter,
        dateFilter: dateFilter || null,
      });
      setAppointments(res?.appointments || []);
      if (res?.stats) setStats(res.stats);
    } catch (err) {
      setError(err?.message || 'Unable to load appointments from the database.');
    } finally {
      setLoading(false);
    }
  }, [searchTerm, statusFilter, dateFilter]);

  useEffect(() => {
    fetchAppointments();
  }, [fetchAppointments, refreshTrigger]);

  const handleShiftPeriod = (direction) => {
    const d = parseIsoLocal(anchorDate);
    if (viewMode === 'daily') {
      d.setDate(d.getDate() + direction);
    } else if (viewMode === 'weekly') {
      d.setDate(d.getDate() + direction * 7);
    } else {
      d.setMonth(d.getMonth() + direction);
    }
    setAnchorDate(toIsoDate(d));
  };

  const handleStatusChange = async (appt, nextStatus) => {
    setBusyId(appt.id);
    try {
      const updated = await updateAppointmentStatus(appt.id, { status: nextStatus });
      onToast?.(
        `Appointment for ${updated.patient_name} marked as ${
          STATUS_META[updated.status]?.label || updated.status
        }.`
      );
      await fetchAppointments();
    } catch (err) {
      onToast?.(err?.message || 'Failed to update appointment status.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const appointmentsByDate = useMemo(() => {
    const map = {};
    appointments.forEach((appt) => {
      const key = appt.appointment_date || '';
      if (!map[key]) map[key] = [];
      map[key].push(appt);
    });
    return map;
  }, [appointments]);

  const weekDays = useMemo(() => buildWeekDays(anchorDate), [anchorDate]);
  const monthCells = useMemo(() => buildMonthGrid(anchorDate), [anchorDate]);
  const dailyAppointments = useMemo(
    () => appointmentsByDate[anchorDate] || [],
    [appointmentsByDate, anchorDate]
  );

  const canMutateSlot = (appt) => {
    const st = String(appt.status || '').toLowerCase();
    return st !== 'completed' && st !== 'cancelled';
  };

  const renderSlotActions = (appt) => {
    const isBusy = busyId === appt.id;
    const editable = canMutateSlot(appt);
    const st = String(appt.status || '').toLowerCase();
    return (
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {editable && st !== 'confirmed' && (
          <Button
            variant="secondary"
            size="sm"
            disabled={isBusy}
            onClick={() => handleStatusChange(appt, 'confirmed')}
          >
            Confirm
          </Button>
        )}
        {editable && (
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={isBusy}
              onClick={() => setFormModalState({ mode: 'reschedule', appointment: appt })}
            >
              Reschedule
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={isBusy}
              onClick={() => setFormModalState({ mode: 'edit', appointment: appt })}
            >
              Edit
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={isBusy}
              onClick={() => handleStatusChange(appt, 'completed')}
            >
              Complete
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={isBusy}
              onClick={() => handleStatusChange(appt, 'no_show')}
            >
              No-show
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={isBusy}
              onClick={() => setCancelTarget(appt)}
            >
              Cancel
            </Button>
          </>
        )}
      </div>
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* KPI Overview Row */}
      <div className="dashboard-grid">
        <div className="col-3">
          <ProgressCard
            title="Today's Appointments"
            value={String(stats.today_count)}
            unit="Today"
            trend={`${stats.upcoming_count} total upcoming`}
            trendDirection="positive"
            icon={CalendarIcon}
            subtitle="Active schedule for today"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Upcoming Appointments"
            value={String(stats.upcoming_count)}
            unit="Booked"
            trend={`${stats.confirmed_count} confirmed • ${stats.scheduled_count} scheduled`}
            trendDirection="positive"
            icon={CheckCircleIcon}
            subtitle="Scheduled, confirmed & rescheduled"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Completed Appointments"
            value={String(stats.completed_count)}
            unit="Done"
            trend={`${stats.no_show_count} no-show recorded`}
            trendDirection="neutral"
            icon={CheckCircleIcon}
            subtitle="Finished clinical visits"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Cancelled Appointments"
            value={String(stats.cancelled_count)}
            unit="Cancelled"
            trend="Released slots open for booking"
            trendDirection="neutral"
            icon={AlertCircleIcon}
            subtitle={`${stats.total} total stored records`}
          />
        </div>
      </div>

      {/* Main Calendar & Schedule Card */}
      <Card
        title={
          effectiveClinic?.clinic_name
            ? `${effectiveClinic.clinic_name} — ${
                roleMode === 'admin' ? 'Clinic Appointment Schedule' : 'My Appointment Schedule'
              }`
            : roleMode === 'admin'
            ? 'Clinic Appointment Schedule'
            : 'My Appointment Schedule'
        }
        subtitle={
          effectiveClinic?.opening_time && effectiveClinic?.closing_time
            ? `Operating hours: ${effectiveClinic.opening_time}–${effectiveClinic.closing_time} (${
                effectiveClinic.timezone || 'UTC'
              }) • Default slot: ${effectiveClinic.default_appointment_duration_minutes || 30} min`
            : roleMode === 'admin'
            ? 'Manage clinic-wide bookings, therapist assignments, reschedules, and cancellations'
            : 'Schedule and manage appointments strictly for your assigned rehabilitation patients'
        }
        action={
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Button variant="outline" size="sm" icon={RefreshIcon} onClick={fetchAppointments}>
              Refresh
            </Button>
            <Button
              variant="primary"
              size="sm"
              icon={CalendarIcon}
              disabled={patients.filter((p) => p.is_active !== false).length === 0}
              onClick={() => setFormModalState({ mode: 'create', appointment: null })}
            >
              + Schedule Appointment
            </Button>
          </div>
        }
      >
        {/* View Switcher & Date Navigation */}
        <div className="appt-toolbar">
          <div className="appt-view-switcher" role="tablist" aria-label="Calendar Views">
            {VIEW_MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                role="tab"
                aria-selected={viewMode === m.id}
                className={`appt-view-btn ${viewMode === m.id ? 'active' : ''}`}
                onClick={() => setViewMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>

          {viewMode !== 'list' && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <Button variant="outline" size="sm" onClick={() => handleShiftPeriod(-1)}>
                Prev
              </Button>
              <Button variant="outline" size="sm" onClick={() => setAnchorDate(todayIso)}>
                Today
              </Button>
              <Button variant="outline" size="sm" onClick={() => handleShiftPeriod(1)}>
                Next
              </Button>
              <input
                type="date"
                aria-label="Calendar anchor date"
                className="form-input"
                value={anchorDate}
                onChange={(e) => e.target.value && setAnchorDate(e.target.value)}
                style={{ width: 150, padding: '5px 10px', fontSize: '0.84rem' }}
              />
            </div>
          )}
        </div>

        {/* Search & Filters */}
        <div
          style={{
            display: 'flex',
            gap: 10,
            flexWrap: 'wrap',
            marginBottom: 16,
            paddingBottom: 14,
            borderBottom: '1px solid var(--border-subtle)',
          }}
        >
          <input
            type="text"
            aria-label="Search appointments"
            placeholder={
              roleMode === 'admin'
                ? 'Search patient, physiotherapist, or reason...'
                : 'Search assigned patient or reason...'
            }
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="form-input"
            style={{ flex: '1 1 220px', padding: '7px 12px', fontSize: '0.86rem' }}
          />
          <input
            type="date"
            aria-label="Filter by exact date"
            value={dateFilter}
            onChange={(e) => setDateFilter(e.target.value)}
            className="form-input"
            style={{ width: 160, padding: '7px 10px', fontSize: '0.86rem' }}
          />
          {dateFilter && (
            <Button variant="ghost" size="sm" onClick={() => setDateFilter('')}>
              Clear Date
            </Button>
          )}
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="form-select"
            style={{ width: 160, padding: '7px 10px', fontSize: '0.86rem' }}
          >
            <option value="all">All Statuses</option>
            <option value="scheduled">Scheduled</option>
            <option value="confirmed">Confirmed</option>
            <option value="rescheduled">Rescheduled</option>
            <option value="completed">Completed</option>
            <option value="cancelled">Cancelled</option>
            <option value="no_show">No-show</option>
          </select>
        </div>

        {/* Loading / Error */}
        {loading ? (
          <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Loading clinic appointment schedule...
          </div>
        ) : error ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--danger-text)' }}>
            {error}
          </div>
        ) : (
          <>
            {/* DAILY VIEW */}
            {viewMode === 'daily' && (
              <div>
                <h4 style={{ margin: '0 0 12px', color: 'var(--text-main)' }}>
                  Schedule for{' '}
                  {parseIsoLocal(anchorDate).toLocaleDateString([], {
                    weekday: 'long',
                    year: 'numeric',
                    month: 'long',
                    day: 'numeric',
                  })}{' '}
                  ({dailyAppointments.length})
                </h4>
                {dailyAppointments.length === 0 ? (
                  <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    No appointments scheduled on {anchorDate}.
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {dailyAppointments.map((appt) => (
                      <div
                        key={appt.id}
                        className="appt-slot-card"
                        style={{ padding: '12px 16px', flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}
                      >
                        <div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <strong>{appt.start_time}–{appt.end_time}</strong>
                            <span style={{ fontWeight: 600, color: 'var(--text-main)' }}>{appt.patient_name}</span>
                            {getAppointmentStatusBadge(appt.status)}
                            <span className="badge badge-neutral">
                              {formatAppointmentType(appt.appointment_type)}
                            </span>
                          </div>
                          <div style={{ color: 'var(--text-muted)', marginTop: 4 }}>
                            Physiotherapist: {appt.therapist_name} • {appt.reason}
                          </div>
                        </div>
                        {renderSlotActions(appt)}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* WEEKLY VIEW */}
            {viewMode === 'weekly' && (
              <div className="appt-week-grid">
                {weekDays.map((day) => {
                  const list = appointmentsByDate[day.iso] || [];
                  const isToday = day.iso === todayIso;
                  return (
                    <div key={day.iso} className={`appt-day-col ${isToday ? 'today' : ''}`}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontWeight: 600, fontSize: '0.82rem', color: 'var(--text-main)' }}>
                        <span>{day.label}</span>
                        <span className="badge badge-neutral">{list.length}</span>
                      </div>
                      {list.length === 0 ? (
                        <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginTop: 8 }}>
                          Open day
                        </div>
                      ) : (
                        list.map((appt) => (
                          <div key={appt.id} className="appt-slot-card">
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 4 }}>
                              <strong>{appt.start_time}</strong>
                              {getAppointmentStatusBadge(appt.status)}
                            </div>
                            <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>
                              {appt.patient_name}
                            </div>
                            <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                              {appt.therapist_name}
                            </div>
                            {canMutateSlot(appt) && (
                              <div style={{ display: 'flex', gap: 4, marginTop: 4, flexWrap: 'wrap' }}>
                                <button
                                  type="button"
                                  className="appt-view-btn"
                                  style={{ padding: '2px 6px', fontSize: '0.72rem', background: 'var(--bg-subtle)' }}
                                  onClick={() => setFormModalState({ mode: 'reschedule', appointment: appt })}
                                >
                                  Resched
                                </button>
                                <button
                                  type="button"
                                  className="appt-view-btn"
                                  style={{ padding: '2px 6px', fontSize: '0.72rem', background: 'var(--bg-subtle)' }}
                                  onClick={() => setCancelTarget(appt)}
                                >
                                  Cancel
                                </button>
                              </div>
                            )}
                          </div>
                        ))
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {/* MONTHLY VIEW */}
            {viewMode === 'monthly' && (
              <div>
                <h4 style={{ margin: '0 0 10px', color: 'var(--text-main)' }}>
                  {parseIsoLocal(anchorDate).toLocaleDateString([], { month: 'long', year: 'numeric' })}
                </h4>
                <div className="appt-month-grid" style={{ marginBottom: 6 }}>
                  {WEEKDAY_LABELS.map((w) => (
                    <div
                      key={w}
                      style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--text-muted)', padding: '2px 4px' }}
                    >
                      {w}
                    </div>
                  ))}
                </div>
                <div className="appt-month-grid">
                  {monthCells.map((cell) => {
                    const list = appointmentsByDate[cell.iso] || [];
                    const isToday = cell.iso === todayIso;
                    return (
                      <div
                        key={cell.iso}
                        className={`appt-month-cell ${!cell.inMonth ? 'muted' : ''} ${isToday ? 'today' : ''}`}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.78rem', fontWeight: 600 }}>
                          <span>{cell.dayNum}</span>
                          {list.length > 0 && (
                            <span className="badge badge-primary">{list.length}</span>
                          )}
                        </div>
                        {list.slice(0, 2).map((appt) => (
                          <button
                            key={appt.id}
                            type="button"
                            onClick={() => {
                              setAnchorDate(cell.iso);
                              setViewMode('daily');
                            }}
                            style={{
                              textAlign: 'left',
                              border: 'none',
                              background: 'var(--primary-50)',
                              borderRadius: 4,
                              padding: '3px 5px',
                              fontSize: '0.72rem',
                              cursor: 'pointer',
                              color: 'var(--text-main)',
                            }}
                          >
                            {appt.start_time} {appt.patient_name}
                          </button>
                        ))}
                        {list.length > 2 && (
                          <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                            +{list.length - 2} more
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* LIST VIEW */}
            {viewMode === 'list' && (
              appointments.length === 0 ? (
                <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No appointments match the selected search or status filters.
                </div>
              ) : (
                <div className="data-table-wrapper">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Date &amp; Time</th>
                        <th>Patient</th>
                        <th>Physiotherapist</th>
                        <th>Type &amp; Reason</th>
                        <th>Status</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {appointments.map((appt) => (
                        <tr key={appt.id}>
                          <td style={{ whiteSpace: 'nowrap' }}>
                            <div style={{ fontWeight: 600 }}>{appt.appointment_date}</div>
                            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                              {appt.start_time}–{appt.end_time} ({appt.duration_minutes}m)
                            </div>
                          </td>
                          <td>
                            <div style={{ fontWeight: 600 }}>{appt.patient_name}</div>
                            {appt.patient_email && (
                              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                                {appt.patient_email}
                              </div>
                            )}
                          </td>
                          <td>{appt.therapist_name}</td>
                          <td style={{ maxWidth: 260 }}>
                            <div style={{ fontSize: '0.82rem', fontWeight: 600 }}>
                              {formatAppointmentType(appt.appointment_type)}
                            </div>
                            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                              {appt.reason}
                            </div>
                          </td>
                          <td>{getAppointmentStatusBadge(appt.status)}</td>
                          <td>{renderSlotActions(appt)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            )}
          </>
        )}
      </Card>

      {formModalState && (
        <AppointmentFormModal
          mode={formModalState.mode}
          roleMode={roleMode}
          appointment={formModalState.appointment}
          patients={patients}
          therapists={therapists}
          clinicSettings={effectiveClinic}
          defaultDate={anchorDate}
          onClose={() => setFormModalState(null)}
          onSuccess={(saved, mode) => {
            setFormModalState(null);
            onToast?.(
              mode === 'create'
                ? `Scheduled appointment for ${saved.patient_name} on ${saved.appointment_date} (${saved.start_time}).`
                : mode === 'reschedule'
                ? `Rescheduled appointment to ${saved.appointment_date} (${saved.start_time}–${saved.end_time}).`
                : `Updated appointment details for ${saved.patient_name}.`
            );
            fetchAppointments();
          }}
        />
      )}

      {cancelTarget && (
        <AppointmentCancelModal
          appointment={cancelTarget}
          onClose={() => setCancelTarget(null)}
          onCancelled={(cancelled) => {
            setCancelTarget(null);
            onToast?.(
              `Cancelled appointment for ${cancelled.patient_name} on ${cancelled.appointment_date}.`
            );
            fetchAppointments();
          }}
        />
      )}
    </div>
  );
};

export default AppointmentScheduler;

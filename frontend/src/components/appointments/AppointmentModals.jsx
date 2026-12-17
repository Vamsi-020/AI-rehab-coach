import React, { useMemo, useState } from 'react';
import { AlertCircleIcon, CloseIcon } from '../common/Icons';
import Button from '../common/Button';
import {
  cancelAppointment,
  createAppointment,
  rescheduleAppointment,
  updateAppointment,
} from '../../api/client';

export const APPOINTMENT_TYPE_OPTIONS = [
  { value: 'initial_assessment', label: 'Initial Assessment' },
  { value: 'rehab_session', label: 'Rehab Session' },
  { value: 'follow_up', label: 'Follow-Up' },
  { value: 'progress_review', label: 'Progress Review' },
  { value: 'consultation', label: 'Consultation' },
  { value: 'discharge_review', label: 'Discharge Review' },
];

export const DURATION_OPTIONS = [15, 30, 45, 60, 90, 120];

export function detectLocalTimezone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

export function computeTimezoneOffsetMinutes(dateStr, timeStr) {
  if (!dateStr || !timeStr) {
    return -new Date().getTimezoneOffset();
  }
  const dt = new Date(`${dateStr}T${timeStr}:00`);
  if (Number.isNaN(dt.getTime())) {
    return -new Date().getTimezoneOffset();
  }
  return -dt.getTimezoneOffset();
}

function addMinutesToHm(startHm, durationMinutes) {
  const parts = String(startHm || '09:00').split(':');
  const h = Number(parts[0]) || 9;
  const m = Number(parts[1]) || 0;
  const total = Math.min(23 * 60 + 59, h * 60 + m + (Number(durationMinutes) || 30));
  const outH = String(Math.floor(total / 60)).padStart(2, '0');
  const outM = String(total % 60).padStart(2, '0');
  return `${outH}:${outM}`;
}

function ModalFrame({ title, subtitle, maxWidth = 580, onClose, children }) {
  return (
    <div
      className="modal-overlay"
      style={{
        position: 'fixed',
        inset: 0,
        backgroundColor: 'var(--bg-overlay)',
        backdropFilter: 'blur(4px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
        padding: '1rem',
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        style={{
          background: 'var(--bg-card)',
          borderRadius: 'var(--radius-lg)',
          border: '1px solid var(--border-subtle)',
          boxShadow: 'var(--shadow-lg)',
          width: '100%',
          maxWidth,
          maxHeight: '90vh',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px 22px',
            borderBottom: '1px solid var(--border-subtle)',
          }}
        >
          <div>
            <h3 style={{ margin: 0, fontSize: '1.08rem', color: 'var(--text-main)' }}>{title}</h3>
            {subtitle && (
              <p style={{ margin: '2px 0 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                {subtitle}
              </p>
            )}
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
          >
            <CloseIcon size={18} />
          </button>
        </div>
        <div style={{ padding: '18px 22px', overflowY: 'auto' }}>{children}</div>
      </div>
    </div>
  );
}

export const AppointmentFormModal = ({
  mode = 'create', // 'create' | 'edit' | 'reschedule'
  roleMode = 'admin', // 'admin' | 'physio'
  appointment = null,
  patients = [],
  therapists = [],
  clinicSettings = null,
  defaultDate = '',
  onClose,
  onSuccess,
}) => {
  const todayIso = defaultDate || new Date().toISOString().slice(0, 10);
  const activePatients = useMemo(
    () => patients.filter((p) => p.is_active !== false),
    [patients]
  );
  const activeTherapists = useMemo(
    () =>
      therapists.filter(
        (t) => t.is_active !== false && String(t.status || 'active').toLowerCase() !== 'inactive'
      ),
    [therapists]
  );

  const getPatientKey = (p) => p.user_id || p.id || p.patient_id || '';

  const [patientId, setPatientId] = useState(() => {
    if (appointment?.patient_user_id || appointment?.patient_id) {
      return appointment.patient_user_id || appointment.patient_id;
    }
    return activePatients[0] ? getPatientKey(activePatients[0]) : '';
  });

  const [therapistUserId, setTherapistUserId] = useState(() => {
    if (appointment?.therapist_user_id) return appointment.therapist_user_id;
    const firstPatient = activePatients[0];
    if (firstPatient?.assigned_therapist_id) return firstPatient.assigned_therapist_id;
    return activeTherapists[0]?.user_id || activeTherapists[0]?.id || '';
  });

  const [appointmentDate, setAppointmentDate] = useState(
    appointment?.appointment_date || todayIso
  );
  const [startTime, setStartTime] = useState(
    appointment?.start_time || clinicSettings?.opening_time || '10:00'
  );
  const [durationMinutes, setDurationMinutes] = useState(
    appointment?.duration_minutes ?? (clinicSettings?.default_appointment_duration_minutes ?? 30)
  );
  const [timezoneName, setTimezoneName] = useState(
    appointment?.timezone || clinicSettings?.timezone || detectLocalTimezone()
  );
  const [appointmentType, setAppointmentType] = useState(
    appointment?.appointment_type || 'rehab_session'
  );
  const [reason, setReason] = useState(appointment?.reason || '');
  const [clinicalNotes, setClinicalNotes] = useState(appointment?.clinical_notes || '');

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  const handlePatientChange = (nextPid) => {
    setPatientId(nextPid);
    if (roleMode === 'admin' && mode === 'create') {
      const found = activePatients.find((p) => getPatientKey(p) === nextPid);
      if (found?.assigned_therapist_id) {
        const activeMatch = activeTherapists.find(
          (t) => (t.user_id || t.id) === found.assigned_therapist_id
        );
        if (activeMatch) {
          setTherapistUserId(activeMatch.user_id || activeMatch.id);
        }
      }
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);

    if (mode === 'create' && !patientId) {
      setError('Please select an active patient.');
      return;
    }
    if (roleMode === 'admin' && mode !== 'reschedule' && !therapistUserId) {
      setError('Please select an active physiotherapist.');
      return;
    }
    if (!appointmentDate || !startTime) {
      setError('Appointment date and start time are required.');
      return;
    }
    if (mode !== 'reschedule' && reason.trim().length < 2) {
      setError('Please provide a brief reason for the appointment.');
      return;
    }

    const tzOffsetMin = computeTimezoneOffsetMinutes(appointmentDate, startTime);
    setSubmitting(true);
    try {
      let saved;
      if (mode === 'create') {
        const payload = {
          patient_id: patientId,
          appointment_date: appointmentDate,
          start_time: startTime,
          duration_minutes: Number(durationMinutes) || 30,
          timezone: timezoneName.trim() || 'UTC',
          timezone_offset_minutes: tzOffsetMin,
          appointment_type: appointmentType,
          reason: reason.trim(),
          clinical_notes: clinicalNotes.trim() || null,
        };
        if (roleMode === 'admin') {
          payload.therapist_user_id = therapistUserId;
        }
        saved = await createAppointment(payload);
      } else if (mode === 'reschedule' && appointment) {
        saved = await rescheduleAppointment(appointment.id, {
          appointment_date: appointmentDate,
          start_time: startTime,
          duration_minutes: Number(durationMinutes) || 30,
          timezone: timezoneName.trim() || 'UTC',
          timezone_offset_minutes: tzOffsetMin,
          reason: reason.trim() || undefined,
          clinical_notes: clinicalNotes.trim() || undefined,
        });
      } else if (appointment) {
        const payload = {
          appointment_date: appointmentDate,
          start_time: startTime,
          duration_minutes: Number(durationMinutes) || 30,
          timezone: timezoneName.trim() || 'UTC',
          timezone_offset_minutes: tzOffsetMin,
          appointment_type: appointmentType,
          reason: reason.trim(),
          clinical_notes: clinicalNotes.trim() || '',
        };
        if (roleMode === 'admin') {
          payload.therapist_user_id = therapistUserId;
        }
        saved = await updateAppointment(appointment.id, payload);
      }
      onSuccess?.(saved, mode);
    } catch (err) {
      setError(err?.message || 'Unable to save appointment. Check for scheduling conflicts.');
    } finally {
      setSubmitting(false);
    }
  };

  const titleMap = {
    create: 'Schedule New Appointment',
    edit: `Edit Appointment — ${appointment?.patient_name || ''}`,
    reschedule: `Reschedule Appointment — ${appointment?.patient_name || ''}`,
  };

  return (
    <ModalFrame
      title={titleMap[mode] || 'Appointment'}
      subtitle={
        mode === 'reschedule'
          ? 'Choose a new date/time window. Overlap conflicts for both physiotherapist and patient are automatically blocked.'
          : 'Double-booking conflicts for physiotherapists and patients are checked atomically.'
      }
      maxWidth={600}
      onClose={() => !submitting && onClose?.()}
    >
      {error && (
        <div
          role="alert"
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            gap: 8,
            padding: '10px 14px',
            marginBottom: 14,
            borderRadius: 'var(--radius-md)',
            background: 'var(--danger-bg)',
            border: '1px solid var(--danger-border)',
            color: 'var(--danger-text)',
            fontSize: '0.86rem',
          }}
        >
          <AlertCircleIcon size={16} />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {mode === 'create' && (
          <div>
            <label className="form-label" htmlFor="appt-patient-select">
              Patient *
            </label>
            <select
              id="appt-patient-select"
              className="form-select"
              required
              value={patientId}
              onChange={(e) => handlePatientChange(e.target.value)}
            >
              <option value="">-- Select Patient --</option>
              {activePatients.map((p) => {
                const key = getPatientKey(p);
                return (
                  <option key={key} value={key}>
                    {p.full_name || p.name} ({p.injury_condition || p.condition || 'Rehab'})
                  </option>
                );
              })}
            </select>
          </div>
        )}

        {roleMode === 'admin' && mode !== 'reschedule' && (
          <div>
            <label className="form-label" htmlFor="appt-therapist-select">
              Physiotherapist *
            </label>
            <select
              id="appt-therapist-select"
              className="form-select"
              required
              value={therapistUserId}
              onChange={(e) => setTherapistUserId(e.target.value)}
            >
              <option value="">-- Select Active Physiotherapist --</option>
              {activeTherapists.map((t) => {
                const key = t.user_id || t.id;
                return (
                  <option key={key} value={key}>
                    {t.full_name || t.name} {t.specialty ? `(${t.specialty})` : ''}
                  </option>
                );
              })}
            </select>
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 12 }}>
          <div>
            <label className="form-label" htmlFor="appt-date-input">
              Date *
            </label>
            <input
              id="appt-date-input"
              type="date"
              className="form-input"
              required
              value={appointmentDate}
              onChange={(e) => setAppointmentDate(e.target.value)}
            />
          </div>
          <div>
            <label className="form-label" htmlFor="appt-start-input">
              Start Time *
            </label>
            <input
              id="appt-start-input"
              type="time"
              className="form-input"
              required
              value={startTime}
              onChange={(e) => setStartTime(e.target.value)}
            />
          </div>
          <div>
            <label className="form-label" htmlFor="appt-duration-select">
              Duration
            </label>
            <select
              id="appt-duration-select"
              className="form-select"
              value={durationMinutes}
              onChange={(e) => setDurationMinutes(Number(e.target.value))}
            >
              {DURATION_OPTIONS.map((d) => (
                <option key={d} value={d}>
                  {d} min (ends {addMinutesToHm(startTime, d)})
                </option>
              ))}
            </select>
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
          {mode !== 'reschedule' && (
            <div>
              <label className="form-label" htmlFor="appt-type-select">
                Appointment Type
              </label>
              <select
                id="appt-type-select"
                className="form-select"
                value={appointmentType}
                onChange={(e) => setAppointmentType(e.target.value)}
              >
                {APPOINTMENT_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div>
            <label className="form-label" htmlFor="appt-tz-input">
              Timezone
            </label>
            <input
              id="appt-tz-input"
              type="text"
              className="form-input"
              value={timezoneName}
              onChange={(e) => setTimezoneName(e.target.value)}
              placeholder="Asia/Kolkata or UTC"
            />
          </div>
        </div>

        <div>
          <label className="form-label" htmlFor="appt-reason-input">
            Reason for Appointment {mode !== 'reschedule' ? '*' : '(Optional update)'}
          </label>
          <input
            id="appt-reason-input"
            type="text"
            className="form-input"
            required={mode !== 'reschedule'}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="e.g., Post-op shoulder mobility review"
          />
        </div>

        <div>
          <label className="form-label" htmlFor="appt-notes-input">
            Clinical Notes (Clinician / Admin Only)
          </label>
          <textarea
            id="appt-notes-input"
            rows={2}
            className="form-input"
            value={clinicalNotes}
            onChange={(e) => setClinicalNotes(e.target.value)}
            placeholder="Internal clinical focus or equipment preparation notes..."
          />
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, paddingTop: 4 }}>
          <Button variant="outline" size="md" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="md" disabled={submitting}>
            {submitting
              ? 'Saving...'
              : mode === 'create'
              ? 'Book Appointment'
              : mode === 'reschedule'
              ? 'Confirm Reschedule'
              : 'Save Changes'}
          </Button>
        </div>
      </form>
    </ModalFrame>
  );
};

export const AppointmentCancelModal = ({ appointment, onClose, onCancelled }) => {
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  if (!appointment) return null;

  const handleConfirm = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await cancelAppointment(appointment.id, reason);
      onCancelled?.(res);
    } catch (err) {
      setError(err?.message || 'Unable to cancel appointment.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalFrame
      title="Cancel Appointment?"
      subtitle={`${appointment.patient_name} with ${appointment.therapist_name}`}
      maxWidth={460}
      onClose={() => !submitting && onClose?.()}
    >
      {error && (
        <div
          role="alert"
          style={{
            padding: '10px 12px',
            marginBottom: 12,
            borderRadius: 'var(--radius-md)',
            background: 'var(--danger-bg)',
            color: 'var(--danger-text)',
            fontSize: '0.84rem',
          }}
        >
          {error}
        </div>
      )}

      <p style={{ margin: '0 0 12px', fontSize: '0.9rem', color: 'var(--text-main)' }}>
        Cancelling the slot on <strong>{appointment.appointment_date}</strong> ({appointment.start_time}–
        {appointment.end_time}) will notify the participant and release the time slot for new bookings.
      </p>

      <form onSubmit={handleConfirm} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <label className="form-label" htmlFor="appt-cancel-reason">
            Cancellation Reason (Optional)
          </label>
          <input
            id="appt-cancel-reason"
            type="text"
            className="form-input"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="e.g., Patient requested reschedule"
          />
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <Button variant="outline" size="md" onClick={onClose} disabled={submitting}>
            Keep Appointment
          </Button>
          <Button type="submit" variant="danger" size="md" disabled={submitting}>
            {submitting ? 'Cancelling...' : 'Confirm Cancellation'}
          </Button>
        </div>
      </form>
    </ModalFrame>
  );
};

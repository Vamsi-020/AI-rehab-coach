import React, { useEffect, useState } from 'react';
import { CloseIcon } from '../common/Icons';
import Button from '../common/Button';
import { getAdminSessions } from '../../api/client';
import { getRoleDisplayLabel } from '../../utils/roles';

function ModalFrame({ title, subtitle, maxWidth = 520, onClose, children }) {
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
            <CloseIcon size={20} />
          </button>
        </div>
        <div style={{ padding: '20px 22px', overflowY: 'auto' }}>{children}</div>
      </div>
    </div>
  );
}

export const AdminPatientProfileModal = ({
  patient,
  formatTimestamp,
  onClose,
  onOpenEdit,
  onOpenAssign,
  canAssign,
}) => {
  const [sessions, setSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

  useEffect(() => {
    if (!patient) return undefined;
    let cancelled = false;

    getAdminSessions({ patientId: patient.user_id || patient.id, limit: 15 })
      .then((res) => {
        if (!cancelled) {
          setSessions(res?.sessions || []);
          setLoadError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setLoadError(err?.message || 'Unable to load patient session records.');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [patient]);

  if (!patient) return null;

  return (
    <ModalFrame
      title={`Patient Profile: ${patient.full_name}`}
      subtitle={patient.email}
      maxWidth={680}
      onClose={onClose}
    >
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
          gap: 12,
          marginBottom: 18,
          padding: 14,
          borderRadius: 'var(--radius-md)',
          background: 'var(--bg-subtle)',
        }}
      >
        <div>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Account Status</div>
          <span className={`badge ${patient.is_active ? 'badge-success' : 'badge-danger'}`}>
            {patient.is_active ? 'Active' : 'Inactive'}
          </span>
        </div>
        <div>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Assigned Clinician</div>
          <div style={{ fontWeight: 600, fontSize: '0.88rem' }}>
            {patient.assigned_therapist_name || 'Unassigned'}
          </div>
        </div>
        <div>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Clinical Condition</div>
          <div style={{ fontWeight: 600, fontSize: '0.88rem' }}>
            {patient.injury_condition || 'Not recorded'}
          </div>
        </div>
        <div>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Protocol &amp; Side</div>
          <div style={{ fontWeight: 600, fontSize: '0.88rem', textTransform: 'capitalize' }}>
            {patient.protocol_stage || 'Not set'}
            {patient.affected_side ? ` • ${patient.affected_side}` : ''}
          </div>
        </div>
        <div>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Sessions / Active Rx</div>
          <div style={{ fontWeight: 600, fontSize: '0.88rem' }}>
            {patient.sessions_count} sessions • {patient.active_assignments_count} active Rx
          </div>
        </div>
        <div>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Registered</div>
          <div style={{ fontWeight: 600, fontSize: '0.86rem' }}>{formatTimestamp(patient.created_at)}</div>
        </div>
      </div>

      <h4 style={{ margin: '0 0 10px', fontSize: '0.96rem', color: 'var(--text-main)' }}>
        Recent Rehabilitation Sessions
      </h4>

      {loading && (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.88rem' }}>Loading stored sessions…</p>
      )}
      {!loading && loadError && (
        <div
          style={{
            padding: '10px 12px',
            borderRadius: 'var(--radius-md)',
            background: 'var(--danger-bg)',
            border: '1px solid var(--danger-border)',
            color: 'var(--danger-text)',
            fontSize: '0.85rem',
          }}
        >
          {loadError}
        </div>
      )}
      {!loading && !loadError && sessions.length === 0 && (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.88rem' }}>
          No rehabilitation sessions recorded for this patient yet.
        </p>
      )}
      {!loading && !loadError && sessions.length > 0 && (
        <div className="data-table-wrapper" style={{ marginBottom: 18 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Exercise</th>
                <th>Reps / Sets</th>
                <th>Quality</th>
                <th>Date</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id}>
                  <td style={{ fontWeight: 600 }}>{s.exercise_name}</td>
                  <td>{s.reps_completed} reps / {s.sets_completed} sets</td>
                  <td>
                    {s.average_form_accuracy_pct != null
                      ? `${s.average_form_accuracy_pct}%`
                      : 'Unavailable'}
                  </td>
                  <td style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    {formatTimestamp(s.created_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, flexWrap: 'wrap', marginTop: 16 }}>
        <Button variant="outline" size="sm" onClick={onOpenEdit}>
          Edit Profile
        </Button>
        <Button variant="secondary" size="sm" disabled={!canAssign} onClick={onOpenAssign}>
          {patient.assigned_therapist_id ? 'Reassign Clinician' : 'Assign Clinician'}
        </Button>
        <Button variant="primary" size="sm" onClick={onClose}>
          Close
        </Button>
      </div>
    </ModalFrame>
  );
};

export const AdminEditPatientModal = ({
  patient,
  submitting,
  error,
  onClose,
  onSubmit,
}) => {
  const [form, setForm] = useState({
    full_name: patient?.full_name || '',
    injury_condition: patient?.injury_condition || '',
    affected_side: patient?.affected_side || 'right',
    protocol_stage: patient?.protocol_stage || '',
  });

  if (!patient) return null;

  return (
    <ModalFrame
      title="Edit Patient Profile"
      subtitle={patient.email}
      maxWidth={460}
      onClose={onClose}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit(form);
        }}
      >
        {error && (
          <div
            style={{
              padding: '10px 12px',
              marginBottom: 14,
              borderRadius: 'var(--radius-md)',
              background: 'var(--danger-bg)',
              border: '1px solid var(--danger-border)',
              color: 'var(--danger-text)',
              fontSize: '0.86rem',
            }}
          >
            {error}
          </div>
        )}

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pat-name">Full Name</label>
          <input
            id="edit-pat-name"
            type="text"
            className="form-input"
            required
            minLength={2}
            value={form.full_name}
            onChange={(e) => setForm((f) => ({ ...f, full_name: e.target.value }))}
            disabled={submitting}
          />
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pat-condition">Clinical Condition</label>
          <input
            id="edit-pat-condition"
            type="text"
            className="form-input"
            value={form.injury_condition}
            onChange={(e) => setForm((f) => ({ ...f, injury_condition: e.target.value }))}
            placeholder="e.g., Rotator Cuff Rehabilitation"
            disabled={submitting}
          />
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pat-side">Affected Side</label>
          <select
            id="edit-pat-side"
            className="form-select"
            value={form.affected_side}
            onChange={(e) => setForm((f) => ({ ...f, affected_side: e.target.value }))}
            disabled={submitting}
          >
            <option value="right">Right</option>
            <option value="left">Left</option>
            <option value="bilateral">Bilateral</option>
            <option value="central">Central</option>
          </select>
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pat-stage">Protocol Stage</label>
          <input
            id="edit-pat-stage"
            type="text"
            className="form-input"
            value={form.protocol_stage}
            onChange={(e) => setForm((f) => ({ ...f, protocol_stage: e.target.value }))}
            placeholder="e.g., Phase 1 Protocol"
            disabled={submitting}
          />
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
          <Button type="button" variant="outline" size="md" disabled={submitting} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="md" disabled={submitting}>
            {submitting ? 'Saving...' : 'Save Patient Details'}
          </Button>
        </div>
      </form>
    </ModalFrame>
  );
};

export const AdminEditTherapistModal = ({
  therapist,
  submitting,
  error,
  onClose,
  onSubmit,
}) => {
  const [form, setForm] = useState({
    full_name: therapist?.full_name || '',
    specialty: therapist?.specialty || '',
    clinic_organization: therapist?.clinic_organization || '',
    license_number: therapist?.license_number || '',
    referral_code: therapist?.referral_code || '',
    is_accepting_patients: therapist?.is_accepting_patients ?? true,
  });

  if (!therapist) return null;

  return (
    <ModalFrame
      title="Edit Clinician Profile"
      subtitle={`${therapist.email} • ${getRoleDisplayLabel(therapist.role)}`}
      maxWidth={480}
      onClose={onClose}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit(form);
        }}
      >
        {error && (
          <div
            style={{
              padding: '10px 12px',
              marginBottom: 14,
              borderRadius: 'var(--radius-md)',
              background: 'var(--danger-bg)',
              border: '1px solid var(--danger-border)',
              color: 'var(--danger-text)',
              fontSize: '0.86rem',
            }}
          >
            {error}
          </div>
        )}

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pt-name">Full Name</label>
          <input
            id="edit-pt-name"
            type="text"
            className="form-input"
            required
            minLength={2}
            value={form.full_name}
            onChange={(e) => setForm((f) => ({ ...f, full_name: e.target.value }))}
            disabled={submitting}
          />
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pt-specialty">Clinical Specialty</label>
          <input
            id="edit-pt-specialty"
            type="text"
            className="form-input"
            value={form.specialty}
            onChange={(e) => setForm((f) => ({ ...f, specialty: e.target.value }))}
            placeholder="e.g., Orthopedic & Shoulder Rehabilitation"
            disabled={submitting}
          />
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pt-org">Clinic / Organization</label>
          <input
            id="edit-pt-org"
            type="text"
            className="form-input"
            value={form.clinic_organization}
            onChange={(e) => setForm((f) => ({ ...f, clinic_organization: e.target.value }))}
            placeholder="e.g., AI Rehab Clinic"
            disabled={submitting}
          />
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pt-license">License Number</label>
          <input
            id="edit-pt-license"
            type="text"
            className="form-input"
            value={form.license_number}
            onChange={(e) => setForm((f) => ({ ...f, license_number: e.target.value }))}
            placeholder="e.g., PT-98421"
            disabled={submitting}
          />
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="edit-pt-referral">Referral Code (Optional)</label>
          <input
            id="edit-pt-referral"
            type="text"
            maxLength={32}
            className="form-input"
            value={form.referral_code}
            onChange={(e) => setForm((f) => ({ ...f, referral_code: e.target.value.toUpperCase() }))}
            placeholder="e.g., PHYSIO-101"
            disabled={submitting}
          />
        </div>

        <div className="form-group" style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <input
            id="edit-pt-accepting"
            type="checkbox"
            checked={Boolean(form.is_accepting_patients)}
            onChange={(e) => setForm((f) => ({ ...f, is_accepting_patients: e.target.checked }))}
            disabled={submitting}
          />
          <label htmlFor="edit-pt-accepting" style={{ fontSize: '0.88rem', color: 'var(--text-main)' }}>
            Accepting new patient assignments
          </label>
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
          <Button type="button" variant="outline" size="md" disabled={submitting} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="md" disabled={submitting}>
            {submitting ? 'Saving...' : 'Save Clinician Details'}
          </Button>
        </div>
      </form>
    </ModalFrame>
  );
};

export const AdminTherapistCaseloadModal = ({
  therapist,
  patients,
  onClose,
  onReassignPatient,
}) => {
  if (!therapist) return null;

  const assigned = patients.filter(
    (p) =>
      p.assigned_therapist_id === therapist.user_id ||
      (therapist.therapist_profile_id && p.assigned_therapist_id === therapist.therapist_profile_id)
  );

  return (
    <ModalFrame
      title={`Assigned Patients — ${therapist.full_name}`}
      subtitle={`${assigned.length} assigned patients • ${therapist.specialty || 'Physical Therapy'}`}
      maxWidth={640}
      onClose={onClose}
    >
      {assigned.length === 0 ? (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>
          No patients are currently assigned to this physiotherapist.
        </p>
      ) : (
        <div className="data-table-wrapper" style={{ marginBottom: 16 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Patient</th>
                <th>Condition</th>
                <th>Sessions / Rx</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {assigned.map((p) => (
                <tr key={p.user_id}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{p.full_name}</div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{p.email}</div>
                  </td>
                  <td>{p.injury_condition || 'Pending'}</td>
                  <td>{p.sessions_count} / {p.active_assignments_count} active</td>
                  <td>
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={!p.is_active}
                      onClick={() => onReassignPatient(p)}
                    >
                      Reassign
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <Button variant="primary" size="sm" onClick={onClose}>
          Close
        </Button>
      </div>
    </ModalFrame>
  );
};

export const AdminConfirmStatusModal = ({
  target,
  submitting,
  onCancel,
  onConfirm,
}) => {
  if (!target) return null;
  const nextActive = !target.is_active;

  return (
    <ModalFrame
      title={nextActive ? 'Activate Account' : 'Deactivate Account'}
      subtitle={target.email}
      maxWidth={440}
      onClose={onCancel}
    >
      <p style={{ margin: '0 0 18px', fontSize: '0.92rem', color: 'var(--text-body)', lineHeight: 1.5 }}>
        {nextActive ? (
          <>
            Restore login access for <strong>{target.full_name}</strong> ({getRoleDisplayLabel(target.role)})?
          </>
        ) : (
          <>
            Deactivate <strong>{target.full_name}</strong> ({getRoleDisplayLabel(target.role)})? Their historical
            clinical records, prescriptions, and rehabilitation sessions will be preserved.
          </>
        )}
      </p>
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
        <Button type="button" variant="outline" size="md" disabled={submitting} onClick={onCancel}>
          Cancel
        </Button>
        <Button
          type="button"
          variant={nextActive ? 'primary' : 'danger'}
          size="md"
          disabled={submitting}
          onClick={onConfirm}
        >
          {submitting ? 'Updating...' : nextActive ? 'Confirm Activate' : 'Confirm Deactivate'}
        </Button>
      </div>
    </ModalFrame>
  );
};

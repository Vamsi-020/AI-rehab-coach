import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircleIcon,
  CheckCircleIcon,
  CloseIcon,
  RefreshIcon,
  UserIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import {
  approveAdminRegistration,
  approveTherapistRegistration,
  getAdminRegistrations,
  getTherapistRegistrations,
  rejectAdminRegistration,
  rejectTherapistRegistration,
} from '../../api/client';

function formatDateTime(isoString) {
  if (!isoString) return '—';
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const STATUS_BADGE = {
  pending: { cls: 'badge-warning', label: 'Pending Approval' },
  active: { cls: 'badge-success', label: 'Approved' },
  rejected: { cls: 'badge-danger', label: 'Rejected' },
  inactive: { cls: 'badge-neutral', label: 'Inactive' },
};

/**
 * Shared patient registration review & approval queue for Admin and Physiotherapist portals.
 * Keeps patient payloads minimal and routes actions through scoped backend endpoints.
 */
const RegistrationApprovalPanel = ({
  roleMode = 'admin',
  onAssignPatient = null,
  onChanged = null,
  onToast = null,
}) => {
  const isAdmin = roleMode === 'admin';

  const [registrations, setRegistrations] = useState([]);
  const [referralCode, setReferralCode] = useState(null);
  const [statusFilter, setStatusFilter] = useState('pending');
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actingUserId, setActingUserId] = useState(null);

  const [rejectModalTarget, setRejectModalTarget] = useState(null);
  const [rejectReason, setRejectReason] = useState('');
  const [rejectSubmitting, setRejectSubmitting] = useState(false);
  const [rejectError, setRejectError] = useState(null);

  const loadRegistrations = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = isAdmin
        ? await getAdminRegistrations({
            statusFilter,
            unassignedOnly,
            search: searchTerm.trim() || null,
          })
        : await getTherapistRegistrations({
            statusFilter,
            search: searchTerm.trim() || null,
          });
      setRegistrations(res?.registrations || []);
      if (!isAdmin) {
        setReferralCode(res?.referral_code || null);
      }
    } catch (err) {
      setError(err?.message || 'Unable to load patient registrations.');
    } finally {
      setLoading(false);
    }
  }, [isAdmin, statusFilter, unassignedOnly, searchTerm]);

  useEffect(() => {
    loadRegistrations();
  }, [loadRegistrations]);

  const handleApprove = async (item) => {
    const uid = item?.user_id;
    if (!uid || actingUserId) return;
    setActingUserId(uid);
    try {
      const res = isAdmin
        ? await approveAdminRegistration(uid)
        : await approveTherapistRegistration(uid);
      if (onToast) {
        onToast(res?.message || `Approved ${item.full_name}.`);
      }
      await loadRegistrations();
      if (onChanged) {
        await onChanged();
      }
    } catch (err) {
      if (onToast) {
        onToast(err?.message || 'Unable to approve patient registration.', 'error');
      } else {
        setError(err?.message || 'Unable to approve patient registration.');
      }
    } finally {
      setActingUserId(null);
    }
  };

  const handleOpenReject = (item) => {
    setRejectModalTarget(item);
    setRejectReason('');
    setRejectError(null);
  };

  const handleConfirmReject = async (e) => {
    e.preventDefault();
    if (!rejectModalTarget || rejectSubmitting) return;
    setRejectSubmitting(true);
    setRejectError(null);
    try {
      const res = isAdmin
        ? await rejectAdminRegistration(rejectModalTarget.user_id, rejectReason)
        : await rejectTherapistRegistration(rejectModalTarget.user_id, rejectReason);
      const targetName = rejectModalTarget.full_name;
      setRejectModalTarget(null);
      if (onToast) {
        onToast(res?.message || `Rejected registration for ${targetName}.`);
      }
      await loadRegistrations();
      if (onChanged) {
        await onChanged();
      }
    } catch (err) {
      setRejectError(err?.message || 'Unable to reject patient registration.');
    } finally {
      setRejectSubmitting(false);
    }
  };

  return (
    <Card
      title="Patient Registration Approvals"
      subtitle={
        isAdmin
          ? 'Review self-registered patient requests, assign unassigned patients to physiotherapists, and approve or reject clinic access.'
          : 'Review pending patient registrations referred with your code or assigned to you by a clinic administrator.'
      }
      action={
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          {!isAdmin && referralCode && (
            <span
              className="badge badge-primary"
              title="Share this code with patients during registration"
              style={{ fontSize: '0.8rem', padding: '5px 10px' }}
            >
              Your Referral Code: <strong>{referralCode}</strong>
            </span>
          )}
          <input
            type="text"
            placeholder="Search name or email..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="form-input"
            style={{ width: 190, padding: '6px 10px', fontSize: '0.84rem' }}
          />
          <select
            aria-label="Filter registrations by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="form-select"
            style={{ width: 150, padding: '6px 10px', fontSize: '0.84rem' }}
          >
            <option value="pending">Pending Only</option>
            <option value="active">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="all">All Statuses</option>
          </select>
          {isAdmin && (
            <label
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                fontSize: '0.82rem',
                color: 'var(--text-body)',
                cursor: 'pointer',
              }}
            >
              <input
                type="checkbox"
                checked={unassignedOnly}
                onChange={(e) => setUnassignedOnly(e.target.checked)}
              />
              Unassigned only
            </label>
          )}
          <Button variant="ghost" size="sm" icon={RefreshIcon} onClick={loadRegistrations}>
            Refresh
          </Button>
        </div>
      }
    >
      {loading && (
        <div style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          Loading patient registrations...
        </div>
      )}

      {!loading && error && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            padding: '12px 14px',
            borderRadius: 'var(--radius-md)',
            background: 'var(--danger-bg)',
            border: '1px solid var(--danger-border)',
            color: 'var(--danger-text)',
            fontSize: '0.88rem',
            flexWrap: 'wrap',
          }}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <AlertCircleIcon size={16} />
            {error}
          </span>
          <Button variant="outline" size="sm" onClick={loadRegistrations}>
            Retry
          </Button>
        </div>
      )}

      {!loading && !error && registrations.length === 0 && (
        <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <UserIcon size={28} style={{ opacity: 0.6, marginBottom: 8 }} />
          <div style={{ fontWeight: 600, color: 'var(--text-main)', marginBottom: 4 }}>
            No patient registrations match this filter
          </div>
          <div style={{ fontSize: '0.86rem' }}>
            {isAdmin
              ? 'New self-registered patients awaiting triage will appear here.'
              : 'Only registrations using your referral code or assigned to you by an administrator appear here.'}
          </div>
        </div>
      )}

      {!loading && !error && registrations.length > 0 && (
        <div className="data-table-wrapper">
          <table className="data-table">
            <thead>
              <tr>
                <th>Patient</th>
                <th>Focus</th>
                <th>Referral / Assignment</th>
                <th>Status</th>
                <th>Submitted</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {registrations.map((r) => {
                const badge = STATUS_BADGE[String(r.status || 'pending').toLowerCase()] || STATUS_BADGE.pending;
                const isPending = String(r.status || '').toLowerCase() === 'pending';
                const busy = actingUserId === r.user_id;

                return (
                  <tr key={r.user_id}>
                    <td>
                      <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>{r.full_name}</div>
                      <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{r.email}</div>
                    </td>
                    <td style={{ fontSize: '0.86rem' }}>
                      {r.injury_condition || 'General Physical Rehabilitation'}
                    </td>
                    <td>
                      {r.assigned_therapist_name ? (
                        <span className="badge badge-primary">Assigned: {r.assigned_therapist_name}</span>
                      ) : r.requested_therapist_name ? (
                        <span className="badge badge-info">Referral: {r.requested_therapist_name}</span>
                      ) : (
                        <span className="badge badge-warning">Unassigned (Admin triage)</span>
                      )}
                    </td>
                    <td>
                      <span className={`badge ${badge.cls}`}>{badge.label}</span>
                      {r.approval_rejection_reason && (
                        <div style={{ fontSize: '0.76rem', color: 'var(--danger-text)', marginTop: 4, maxWidth: 220 }}>
                          {r.approval_rejection_reason}
                        </div>
                      )}
                    </td>
                    <td style={{ fontSize: '0.8rem', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>
                      {formatDateTime(r.created_at)}
                    </td>
                    <td>
                      {isPending ? (
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          {isAdmin && typeof onAssignPatient === 'function' && (
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={busy}
                              onClick={() =>
                                onAssignPatient({
                                  user_id: r.user_id,
                                  id: r.patient_profile_id || r.user_id,
                                  full_name: r.full_name,
                                  email: r.email,
                                  injury_condition: r.injury_condition,
                                  assigned_therapist_id: r.assigned_therapist_user_id,
                                  status: r.status,
                                  is_active: r.is_active,
                                })
                              }
                            >
                              {r.assigned_therapist_user_id ? 'Reassign' : 'Assign'}
                            </Button>
                          )}
                          <Button
                            variant="primary"
                            size="sm"
                            icon={CheckCircleIcon}
                            disabled={busy}
                            onClick={() => handleApprove(r)}
                          >
                            {busy ? 'Saving...' : 'Approve'}
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busy}
                            onClick={() => handleOpenReject(r)}
                          >
                            Reject
                          </Button>
                        </div>
                      ) : (
                        <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                          {r.approval_reviewed_at ? `Reviewed ${formatDateTime(r.approval_reviewed_at)}` : 'Reviewed'}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {rejectModalTarget && (
        <div
          className="modal-overlay"
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'var(--bg-overlay, rgba(15, 23, 42, 0.5))',
            backdropFilter: 'blur(4px)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1050,
            padding: '1rem',
          }}
        >
          <div
            style={{
              background: 'var(--bg-card, #ffffff)',
              borderRadius: 'var(--radius-lg, 14px)',
              border: '1px solid var(--border-subtle, #e2e8f0)',
              boxShadow: 'var(--shadow-lg)',
              width: '100%',
              maxWidth: 440,
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '16px 20px',
                borderBottom: '1px solid var(--border-subtle, #e2e8f0)',
              }}
            >
              <div>
                <h3 style={{ margin: 0, fontSize: '1.05rem', color: 'var(--text-main)' }}>
                  Reject Patient Registration
                </h3>
                <p style={{ margin: '2px 0 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                  {rejectModalTarget.full_name} ({rejectModalTarget.email})
                </p>
              </div>
              <button
                type="button"
                aria-label="Close rejection dialog"
                onClick={() => setRejectModalTarget(null)}
                style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
              >
                <CloseIcon size={20} />
              </button>
            </div>

            <form onSubmit={handleConfirmReject} style={{ padding: '18px 20px' }}>
              {rejectError && (
                <div
                  style={{
                    padding: '10px 12px',
                    marginBottom: 12,
                    borderRadius: 'var(--radius-md)',
                    background: 'var(--danger-bg)',
                    border: '1px solid var(--danger-border)',
                    color: 'var(--danger-text)',
                    fontSize: '0.85rem',
                  }}
                >
                  {rejectError}
                </div>
              )}

              <div className="form-group">
                <label className="form-label" htmlFor="reject-registration-reason">
                  Rejection Reason (Optional)
                </label>
                <textarea
                  id="reject-registration-reason"
                  rows={3}
                  maxLength={400}
                  className="form-input"
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  placeholder="Provide a brief clinical or administrative explanation..."
                  disabled={rejectSubmitting}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 16 }}>
                <Button
                  type="button"
                  variant="outline"
                  size="md"
                  disabled={rejectSubmitting}
                  onClick={() => setRejectModalTarget(null)}
                >
                  Cancel
                </Button>
                <Button type="submit" variant="danger" size="md" disabled={rejectSubmitting}>
                  {rejectSubmitting ? 'Rejecting...' : 'Confirm Reject'}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </Card>
  );
};

export default RegistrationApprovalPanel;

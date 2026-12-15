import React, { useState, useEffect, useCallback } from 'react';
import {
  ActivityIcon,
  AlertCircleIcon,
  CheckCircleIcon,
  CloseIcon,
  DumbbellIcon,
  RefreshIcon,
  ShieldCheckIcon,
  StethoscopeIcon,
  UserIcon,
} from '../components/common/Icons';
import Button from '../components/common/Button';
import Card from '../components/common/Card';
import NavigationTabs from '../components/common/NavigationTabs';
import PageHeader from '../components/common/PageHeader';
import ProgressCard from '../components/progress/ProgressCard';
import Sidebar from '../components/common/Sidebar';
import { useAuth } from '../context/AuthContext';
import {
  assignPatientToTherapist,
  createAdminUser,
  getAdminActivity,
  getAdminOverview,
  getAdminPatients,
  getAdminTherapists,
  getAdminUsers,
  updateAdminUser,
} from '../api/client';
import { getRoleDisplayLabel } from '../utils/roles';

function formatTimestamp(isoString) {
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

const EVENT_BADGE_MAP = {
  user_registered: { cls: 'badge-primary', label: 'Account' },
  session_logged: { cls: 'badge-success', label: 'Session' },
  prescription_created: { cls: 'badge-warning', label: 'Prescription' },
};

const AdminDashboardPage = ({ onNavigate }) => {
  const { user } = useAuth();

  const [activeTab, setActiveTab] = useState('overview');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [feedbackBanner, setFeedbackBanner] = useState(null);

  // Real MongoDB state
  const [overview, setOverview] = useState(null);
  const [activities, setActivities] = useState([]);
  const [patients, setPatients] = useState([]);
  const [therapists, setTherapists] = useState([]);
  const [usersData, setUsersData] = useState({ users: [], total: 0, page: 1, page_size: 10 });

  // Filters & pagination
  const [patientSearch, setPatientSearch] = useState('');
  const [therapistSearch, setTherapistSearch] = useState('');
  const [userSearch, setUserSearch] = useState('');
  const [userRoleFilter, setUserRoleFilter] = useState('');
  const [userStatusFilter, setUserStatusFilter] = useState('');
  const [userPage, setUserPage] = useState(1);

  // Assignment modal state
  const [assignModalPatient, setAssignModalPatient] = useState(null);
  const [selectedTherapistId, setSelectedTherapistId] = useState('');
  const [assignCondition, setAssignCondition] = useState('');
  const [assignSubmitting, setAssignSubmitting] = useState(false);
  const [assignError, setAssignError] = useState(null);

  // Create user modal state
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [newUserForm, setNewUserForm] = useState({
    full_name: '',
    email: '',
    password: '',
    role: 'physiotherapist',
  });
  const [createSubmitting, setCreateSubmitting] = useState(false);
  const [createError, setCreateError] = useState(null);

  // Per-row action state
  const [updatingUserId, setUpdatingUserId] = useState(null);

  const showToast = (msg, type = 'success') => {
    setFeedbackBanner({ msg, type });
    setTimeout(() => setFeedbackBanner(null), 4500);
  };

  const fetchCoreAdminData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ovRes, actRes, patRes, therRes] = await Promise.all([
        getAdminOverview(),
        getAdminActivity(20),
        getAdminPatients(),
        getAdminTherapists(),
      ]);
      setOverview(ovRes);
      setActivities(actRes?.activities || []);
      setPatients(patRes?.patients || []);
      setTherapists(therRes?.therapists || []);
    } catch (err) {
      setError(
        err?.message ||
          'Unable to connect to the clinic database. Please ensure the backend and MongoDB are available.'
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchUsersList = useCallback(async () => {
    try {
      const res = await getAdminUsers({
        page: userPage,
        pageSize: 10,
        role: userRoleFilter || null,
        isActive:
          userStatusFilter === 'active'
            ? true
            : userStatusFilter === 'inactive'
            ? false
            : null,
        search: userSearch || null,
      });
      setUsersData(res);
    } catch (err) {
      setError(err?.message || 'Unable to load user accounts.');
    }
  }, [userPage, userRoleFilter, userStatusFilter, userSearch]);

  useEffect(() => {
    fetchCoreAdminData();
  }, [fetchCoreAdminData]);

  useEffect(() => {
    fetchUsersList();
  }, [fetchUsersList]);

  const handleRefreshAll = () => {
    fetchCoreAdminData();
    fetchUsersList();
  };

  const handleToggleUserStatus = async (targetUser) => {
    if (!targetUser || targetUser.id === user?.id) return;
    setUpdatingUserId(targetUser.id);
    try {
      const nextActive = !targetUser.is_active;
      await updateAdminUser(targetUser.id, {
        is_active: nextActive,
        status: nextActive ? 'active' : 'inactive',
      });
      showToast(
        `${targetUser.full_name} has been ${nextActive ? 'activated' : 'deactivated'}.`
      );
      await Promise.all([fetchUsersList(), fetchCoreAdminData()]);
    } catch (err) {
      showToast(err?.message || 'Failed to update account status.', 'error');
    } finally {
      setUpdatingUserId(null);
    }
  };

  const openAssignModal = (patient) => {
    setAssignModalPatient(patient);
    const activeTherapists = therapists.filter((t) => t.is_active);
    setSelectedTherapistId(
      patient.assigned_therapist_id ||
        (activeTherapists.length > 0 ? activeTherapists[0].user_id : '')
    );
    setAssignCondition(patient.injury_condition || '');
    setAssignError(null);
  };

  const handleAssignSubmit = async (e) => {
    e.preventDefault();
    if (!assignModalPatient) return;
    if (!selectedTherapistId) {
      setAssignError('Please select an active physiotherapist.');
      return;
    }

    setAssignSubmitting(true);
    setAssignError(null);
    try {
      const updated = await assignPatientToTherapist(assignModalPatient.user_id, {
        therapist_user_id: selectedTherapistId,
        ...(assignCondition.trim() ? { injury_condition: assignCondition.trim() } : {}),
      });
      setAssignModalPatient(null);
      showToast(
        `Assigned ${updated.full_name} to ${updated.assigned_therapist_name || 'physiotherapist'}.`
      );
      await fetchCoreAdminData();
    } catch (err) {
      setAssignError(err?.message || 'Failed to assign patient.');
    } finally {
      setAssignSubmitting(false);
    }
  };

  const handleCreateUserSubmit = async (e) => {
    e.preventDefault();
    setCreateError(null);
    if (newUserForm.password.length < 8) {
      setCreateError('Password must be at least 8 characters.');
      return;
    }

    setCreateSubmitting(true);
    try {
      const res = await createAdminUser({
        full_name: newUserForm.full_name.trim(),
        email: newUserForm.email.trim(),
        password: newUserForm.password,
        role: newUserForm.role,
      });
      setCreateModalOpen(false);
      setNewUserForm({ full_name: '', email: '', password: '', role: 'physiotherapist' });
      showToast(`Provisioned ${res.user?.role || newUserForm.role} account for ${res.user?.full_name}.`);
      await Promise.all([fetchCoreAdminData(), fetchUsersList()]);
    } catch (err) {
      setCreateError(err?.message || 'Unable to provision account.');
    } finally {
      setCreateSubmitting(false);
    }
  };

  const filteredPatients = patients.filter((p) => {
    if (!patientSearch.trim()) return true;
    const term = patientSearch.toLowerCase();
    return (
      p.full_name?.toLowerCase().includes(term) ||
      p.email?.toLowerCase().includes(term) ||
      p.injury_condition?.toLowerCase().includes(term) ||
      p.assigned_therapist_name?.toLowerCase().includes(term)
    );
  });

  const filteredTherapists = therapists.filter((t) => {
    if (!therapistSearch.trim()) return true;
    const term = therapistSearch.toLowerCase();
    return (
      t.full_name?.toLowerCase().includes(term) ||
      t.email?.toLowerCase().includes(term) ||
      t.specialty?.toLowerCase().includes(term) ||
      t.clinic_organization?.toLowerCase().includes(term)
    );
  });

  const activeTherapists = therapists.filter((t) => t.is_active);
  const totalUserPages = Math.max(1, Math.ceil((usersData.total || 0) / (usersData.page_size || 10)));

  const tabs = [
    { id: 'overview', label: 'Overview & Activity' },
    { id: 'patients', label: 'Patients & Assignments', count: patients.length },
    { id: 'therapists', label: 'Physiotherapists', count: therapists.length },
    { id: 'users', label: 'User Accounts', count: usersData.total || 0 },
  ];

  return (
    <div className="dashboard-layout">
      <Sidebar activePage="admin-dashboard" onNavigate={onNavigate} />

      <main className="dashboard-content">
        <PageHeader
          badge="Administrator Portal"
          title="Clinic Administration Dashboard"
          description={`Signed in as ${user?.full_name || 'Administrator'}. Manage clinic accounts, physiotherapists, patient assignments, and activity.`}
          action={
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <Button variant="outline" size="md" icon={RefreshIcon} onClick={handleRefreshAll}>
                Refresh
              </Button>
              <Button
                variant="primary"
                size="md"
                icon={ShieldCheckIcon}
                onClick={() => {
                  setCreateError(null);
                  setCreateModalOpen(true);
                }}
              >
                + Provision Account
              </Button>
            </div>
          }
        />

        {feedbackBanner && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              padding: '12px 16px',
              marginBottom: 20,
              borderRadius: 'var(--radius-md)',
              backgroundColor:
                feedbackBanner.type === 'error' ? 'var(--danger-bg)' : 'var(--success-bg)',
              color:
                feedbackBanner.type === 'error' ? 'var(--danger-text)' : 'var(--success-dark)',
              border: `1px solid ${
                feedbackBanner.type === 'error' ? 'var(--danger-border)' : 'var(--success-border)'
              }`,
              fontSize: '0.9rem',
            }}
          >
            {feedbackBanner.type === 'error' ? (
              <AlertCircleIcon size={18} />
            ) : (
              <CheckCircleIcon size={18} />
            )}
            <span>{feedbackBanner.msg}</span>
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
              color: 'var(--text-muted)',
            }}
          >
            <div
              style={{
                width: 36,
                height: 36,
                border: '3px solid rgba(2, 132, 199, 0.15)',
                borderTopColor: 'var(--primary-600)',
                borderRadius: '50%',
                animation: 'spin 1s linear infinite',
              }}
            />
            <p style={{ margin: 0, fontSize: '0.95rem' }}>
              Loading clinic overview, accounts, and activity from database...
            </p>
          </div>
        )}

        {/* Database / API Error State */}
        {!loading && error && (
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '2.5rem 1.5rem',
              marginBottom: '2rem',
              borderRadius: 'var(--radius-lg)',
              border: '1px solid var(--danger-border)',
              backgroundColor: 'var(--danger-bg)',
              textAlign: 'center',
              gap: '1rem',
            }}
          >
            <AlertCircleIcon size={32} style={{ color: 'var(--danger-text)' }} />
            <div>
              <h4 style={{ margin: '0 0 0.4rem', color: 'var(--text-main)' }}>
                Database Unavailable or Admin Request Failed
              </h4>
              <p style={{ margin: 0, color: 'var(--text-body)', maxWidth: 540, fontSize: '0.9rem' }}>
                {error}
              </p>
            </div>
            <Button variant="secondary" size="sm" icon={RefreshIcon} onClick={handleRefreshAll}>
              Retry Connection
            </Button>
          </div>
        )}

        {/* Live Data Content */}
        {!loading && !error && overview && (
          <>
            {/* Clinic Overview Metric Cards */}
            <div className="dashboard-grid" style={{ marginBottom: 24 }}>
              <div className="col-3">
                <ProgressCard
                  title="Total Patients"
                  value={String(overview.total_patients)}
                  unit="Patients"
                  trend={
                    overview.unassigned_patients > 0
                      ? `${overview.unassigned_patients} unassigned`
                      : 'All patients assigned'
                  }
                  trendDirection={overview.unassigned_patients > 0 ? 'neutral' : 'positive'}
                  icon={UserIcon}
                  subtitle="Registered patient accounts"
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Total Physiotherapists"
                  value={String(overview.total_physiotherapists)}
                  unit="Clinicians"
                  trend={`${overview.active_prescriptions} active prescriptions`}
                  trendDirection="positive"
                  icon={StethoscopeIcon}
                  subtitle="Physiotherapists & therapists"
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Total Users"
                  value={String(overview.total_users)}
                  unit="Accounts"
                  trend={`${overview.active_users} active accounts`}
                  trendDirection="positive"
                  icon={ShieldCheckIcon}
                  subtitle="All clinic roles combined"
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Rehabilitation Sessions"
                  value={String(overview.total_sessions)}
                  unit="Logged"
                  trend={
                    overview.total_sessions > 0
                      ? 'Recorded in database'
                      : 'No sessions recorded yet'
                  }
                  trendDirection={overview.total_sessions > 0 ? 'positive' : 'neutral'}
                  icon={ActivityIcon}
                  subtitle="Completed AI exercise sessions"
                />
              </div>
            </div>

            <NavigationTabs tabs={tabs} activeTab={activeTab} onTabChange={setActiveTab} />

            {/* Tab 1: Overview & Activity */}
            {activeTab === 'overview' && (
              <div className="dashboard-grid">
                <div className="col-8">
                  <Card
                    title="Recent Clinic Activity"
                    subtitle="Chronological log of stored registrations, prescriptions, and rehabilitation sessions"
                    action={
                      <Button variant="ghost" size="sm" icon={RefreshIcon} onClick={fetchCoreAdminData}>
                        Refresh
                      </Button>
                    }
                  >
                    {activities.length === 0 ? (
                      <div style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                        No clinic activity recorded in the database yet.
                      </div>
                    ) : (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                        {activities.map((item) => {
                          const badge = EVENT_BADGE_MAP[item.event_type] || {
                            cls: 'badge-neutral',
                            label: 'Activity',
                          };
                          return (
                            <div
                              key={item.id}
                              style={{
                                display: 'flex',
                                alignItems: 'flex-start',
                                justifyContent: 'space-between',
                                gap: 12,
                                padding: '12px 14px',
                                borderRadius: 'var(--radius-md)',
                                border: '1px solid var(--border-subtle)',
                                background: 'var(--bg-subtle)',
                                flexWrap: 'wrap',
                              }}
                            >
                              <div style={{ flex: 1, minWidth: 220 }}>
                                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                                  <span className={`badge ${badge.cls}`}>{badge.label}</span>
                                  <strong style={{ fontSize: '0.92rem', color: 'var(--text-main)' }}>
                                    {item.title}
                                  </strong>
                                </div>
                                <div style={{ fontSize: '0.84rem', color: 'var(--text-body)' }}>
                                  {item.description}
                                </div>
                              </div>
                              <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>
                                {formatTimestamp(item.timestamp)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </Card>
                </div>

                <div className="col-4">
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                    <Card title="Quick Actions" subtitle="Clinic administration workflows">
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                        <Button
                          variant="primary"
                          size="sm"
                          fullWidth
                          icon={ShieldCheckIcon}
                          onClick={() => {
                            setCreateError(null);
                            setCreateModalOpen(true);
                          }}
                        >
                          Provision Staff or Patient
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          fullWidth
                          icon={UserIcon}
                          onClick={() => setActiveTab('patients')}
                        >
                          Assign Patients ({overview.unassigned_patients} unassigned)
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          fullWidth
                          icon={DumbbellIcon}
                          onClick={() => onNavigate('exercises')}
                        >
                          Inspect Exercise Catalog
                        </Button>
                      </div>
                    </Card>
                  </div>
                </div>
              </div>
            )}

            {/* Tab 2: Patient Management & Assignment */}
            {activeTab === 'patients' && (
              <Card
                title="Patient Management & Clinician Assignment"
                subtitle="View patient accounts, clinical profiles, and assign patients to active physiotherapists"
                action={
                  <input
                    type="text"
                    placeholder="Search patients, condition, clinician..."
                    value={patientSearch}
                    onChange={(e) => setPatientSearch(e.target.value)}
                    className="form-input"
                    style={{ width: 250, padding: '6px 12px', fontSize: '0.85rem' }}
                  />
                }
              >
                {filteredPatients.length === 0 ? (
                  <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    {patients.length === 0
                      ? 'No patient accounts found in the database.'
                      : `No patients match "${patientSearch}".`}
                  </div>
                ) : (
                  <div className="data-table-wrapper">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Patient</th>
                          <th>Clinical Profile</th>
                          <th>Assigned Physiotherapist</th>
                          <th>Sessions / Rx</th>
                          <th>Account Status</th>
                          <th>Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredPatients.map((p) => (
                          <tr key={p.user_id}>
                            <td>
                              <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>{p.full_name}</div>
                              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{p.email}</div>
                            </td>
                            <td>
                              {p.injury_condition ? (
                                <>
                                  <div style={{ fontSize: '0.88rem' }}>{p.injury_condition}</div>
                                  <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
                                    {p.protocol_stage || 'Phase 1'}
                                  </div>
                                </>
                              ) : (
                                <span className="badge badge-neutral">Profile pending assignment</span>
                              )}
                            </td>
                            <td>
                              {p.assigned_therapist_name ? (
                                <span className="badge badge-primary">{p.assigned_therapist_name}</span>
                              ) : (
                                <span className="badge badge-warning">Unassigned</span>
                              )}
                            </td>
                            <td>
                              <span style={{ fontSize: '0.86rem', color: 'var(--text-body)' }}>
                                {p.sessions_count} sessions • {p.active_assignments_count} active Rx
                              </span>
                            </td>
                            <td>
                              <span className={`badge ${p.is_active ? 'badge-success' : 'badge-danger'}`}>
                                {p.is_active ? 'Active' : 'Inactive'}
                              </span>
                            </td>
                            <td>
                              <Button
                                variant="secondary"
                                size="sm"
                                disabled={!p.is_active || activeTherapists.length === 0}
                                onClick={() => openAssignModal(p)}
                              >
                                {p.assigned_therapist_id ? 'Reassign' : 'Assign'}
                              </Button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            )}

            {/* Tab 3: Physiotherapist Management */}
            {activeTab === 'therapists' && (
              <Card
                title="Physiotherapist Directory"
                subtitle="Clinicians authorized to monitor patient rosters and prescribe rehabilitation routines"
                action={
                  <input
                    type="text"
                    placeholder="Search physiotherapists..."
                    value={therapistSearch}
                    onChange={(e) => setTherapistSearch(e.target.value)}
                    className="form-input"
                    style={{ width: 240, padding: '6px 12px', fontSize: '0.85rem' }}
                  />
                }
              >
                {filteredTherapists.length === 0 ? (
                  <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    {therapists.length === 0
                      ? 'No physiotherapist accounts found. Use "+ Provision Account" to create one.'
                      : `No physiotherapists match "${therapistSearch}".`}
                  </div>
                ) : (
                  <div className="data-table-wrapper">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Clinician</th>
                          <th>Role</th>
                          <th>Specialty / Clinic</th>
                          <th>Assigned Patients</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredTherapists.map((t) => (
                          <tr key={t.user_id}>
                            <td>
                              <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>{t.full_name}</div>
                              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{t.email}</div>
                            </td>
                            <td>
                              <span className="badge badge-primary">{getRoleDisplayLabel(t.role)}</span>
                            </td>
                            <td>
                              <div style={{ fontSize: '0.88rem' }}>{t.specialty || 'General Physical Therapy'}</div>
                              <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
                                {t.clinic_organization || 'Clinic Profile Pending'}
                                {t.license_number ? ` • Lic: ${t.license_number}` : ''}
                              </div>
                            </td>
                            <td>
                              <strong>{t.assigned_patients_count}</strong> patients
                            </td>
                            <td>
                              <span className={`badge ${t.is_active ? 'badge-success' : 'badge-danger'}`}>
                                {t.is_active ? 'Active' : 'Inactive'}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            )}

            {/* Tab 4: User Account Management */}
            {activeTab === 'users' && (
              <Card
                title="User Account Management"
                subtitle="Filter accounts, review roles, and activate or deactivate access"
                action={
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <input
                      type="text"
                      placeholder="Search name or email..."
                      value={userSearch}
                      onChange={(e) => {
                        setUserSearch(e.target.value);
                        setUserPage(1);
                      }}
                      className="form-input"
                      style={{ width: 200, padding: '6px 10px', fontSize: '0.84rem' }}
                    />
                    <select
                      value={userRoleFilter}
                      onChange={(e) => {
                        setUserRoleFilter(e.target.value);
                        setUserPage(1);
                      }}
                      className="form-select"
                      style={{ width: 150, padding: '6px 10px', fontSize: '0.84rem' }}
                    >
                      <option value="">All Roles</option>
                      <option value="patient">Patient</option>
                      <option value="physiotherapist">Physiotherapist</option>
                      <option value="therapist">Therapist</option>
                      <option value="admin">Admin</option>
                    </select>
                    <select
                      value={userStatusFilter}
                      onChange={(e) => {
                        setUserStatusFilter(e.target.value);
                        setUserPage(1);
                      }}
                      className="form-select"
                      style={{ width: 130, padding: '6px 10px', fontSize: '0.84rem' }}
                    >
                      <option value="">All Status</option>
                      <option value="active">Active</option>
                      <option value="inactive">Inactive</option>
                    </select>
                  </div>
                }
              >
                {(usersData.users || []).length === 0 ? (
                  <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    No user accounts match the current filters.
                  </div>
                ) : (
                  <>
                    <div className="data-table-wrapper">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Name</th>
                            <th>Email</th>
                            <th>Role</th>
                            <th>Status</th>
                            <th>Created</th>
                            <th>Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {usersData.users.map((u) => {
                            const isSelf = u.id === user?.id;
                            return (
                              <tr key={u.id}>
                                <td style={{ fontWeight: 600, color: 'var(--text-main)' }}>
                                  {u.full_name}
                                  {isSelf && (
                                    <span className="badge badge-neutral" style={{ marginLeft: 8 }}>
                                      You
                                    </span>
                                  )}
                                </td>
                                <td>{u.email}</td>
                                <td>
                                  <span className="badge badge-primary">{getRoleDisplayLabel(u.role)}</span>
                                </td>
                                <td>
                                  <span className={`badge ${u.is_active ? 'badge-success' : 'badge-danger'}`}>
                                    {u.is_active ? 'Active' : 'Inactive'}
                                  </span>
                                </td>
                                <td style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                                  {formatTimestamp(u.created_at)}
                                </td>
                                <td>
                                  <Button
                                    variant={u.is_active ? 'outline' : 'secondary'}
                                    size="sm"
                                    disabled={isSelf || updatingUserId === u.id}
                                    onClick={() => handleToggleUserStatus(u)}
                                  >
                                    {updatingUserId === u.id
                                      ? 'Updating...'
                                      : u.is_active
                                      ? 'Deactivate'
                                      : 'Activate'}
                                  </Button>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>

                    {totalUserPages > 1 && (
                      <div
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          marginTop: 16,
                          paddingTop: 12,
                          borderTop: '1px solid var(--border-subtle)',
                          flexWrap: 'wrap',
                          gap: 10,
                        }}
                      >
                        <span style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                          Page {userPage} of {totalUserPages} • {usersData.total} total accounts
                        </span>
                        <div style={{ display: 'flex', gap: 8 }}>
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={userPage <= 1}
                            onClick={() => setUserPage((p) => Math.max(1, p - 1))}
                          >
                            Previous
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={userPage >= totalUserPages}
                            onClick={() => setUserPage((p) => Math.min(totalUserPages, p + 1))}
                          >
                            Next
                          </Button>
                        </div>
                      </div>
                    )}
                  </>
                )}
              </Card>
            )}
          </>
        )}

        {/* Assign Patient Modal */}
        {assignModalPatient && (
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
              style={{
                background: 'var(--bg-card)',
                borderRadius: 'var(--radius-lg)',
                border: '1px solid var(--border-subtle)',
                boxShadow: 'var(--shadow-lg)',
                width: '100%',
                maxWidth: 480,
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '18px 22px',
                  borderBottom: '1px solid var(--border-subtle)',
                }}
              >
                <div>
                  <h3 style={{ margin: 0, fontSize: '1.1rem', color: 'var(--text-main)' }}>
                    Assign Physiotherapist
                  </h3>
                  <p style={{ margin: '2px 0 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                    Patient: {assignModalPatient.full_name}
                  </p>
                </div>
                <button
                  type="button"
                  aria-label="Close modal"
                  onClick={() => setAssignModalPatient(null)}
                  style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
                >
                  <CloseIcon size={20} />
                </button>
              </div>

              <form onSubmit={handleAssignSubmit} style={{ padding: '20px 22px' }}>
                {assignError && (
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
                    {assignError}
                  </div>
                )}

                <div className="form-group">
                  <label className="form-label" htmlFor="assign-therapist-select">
                    Select Active Physiotherapist
                  </label>
                  <select
                    id="assign-therapist-select"
                    className="form-select"
                    value={selectedTherapistId}
                    onChange={(e) => setSelectedTherapistId(e.target.value)}
                    disabled={assignSubmitting}
                  >
                    {activeTherapists.length === 0 ? (
                      <option value="">No active physiotherapists available</option>
                    ) : (
                      activeTherapists.map((t) => (
                        <option key={t.user_id} value={t.user_id}>
                          {t.full_name} ({getRoleDisplayLabel(t.role)} • {t.assigned_patients_count} patients)
                        </option>
                      ))
                    )}
                  </select>
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="assign-condition-input">
                    Clinical Condition / Protocol (Optional)
                  </label>
                  <input
                    id="assign-condition-input"
                    type="text"
                    className="form-input"
                    value={assignCondition}
                    onChange={(e) => setAssignCondition(e.target.value)}
                    placeholder="e.g., ACL Reconstruction / Rotator Cuff"
                    disabled={assignSubmitting}
                  />
                </div>

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
                  <Button
                    type="button"
                    variant="outline"
                    size="md"
                    disabled={assignSubmitting}
                    onClick={() => setAssignModalPatient(null)}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="submit"
                    variant="primary"
                    size="md"
                    disabled={assignSubmitting || activeTherapists.length === 0}
                  >
                    {assignSubmitting ? 'Saving...' : 'Save Assignment'}
                  </Button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Provision Account Modal */}
        {createModalOpen && (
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
              style={{
                background: 'var(--bg-card)',
                borderRadius: 'var(--radius-lg)',
                border: '1px solid var(--border-subtle)',
                boxShadow: 'var(--shadow-lg)',
                width: '100%',
                maxWidth: 480,
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '18px 22px',
                  borderBottom: '1px solid var(--border-subtle)',
                }}
              >
                <div>
                  <h3 style={{ margin: 0, fontSize: '1.1rem', color: 'var(--text-main)' }}>
                    Provision Clinic Account
                  </h3>
                  <p style={{ margin: '2px 0 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                    Create an administrator, physiotherapist, or patient account
                  </p>
                </div>
                <button
                  type="button"
                  aria-label="Close modal"
                  onClick={() => setCreateModalOpen(false)}
                  style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
                >
                  <CloseIcon size={20} />
                </button>
              </div>

              <form onSubmit={handleCreateUserSubmit} style={{ padding: '20px 22px' }}>
                {createError && (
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
                    {createError}
                  </div>
                )}

                <div className="form-group">
                  <label className="form-label" htmlFor="new-user-name">Full Name</label>
                  <input
                    id="new-user-name"
                    type="text"
                    className="form-input"
                    required
                    minLength={2}
                    value={newUserForm.full_name}
                    onChange={(e) => setNewUserForm((f) => ({ ...f, full_name: e.target.value }))}
                    placeholder="e.g., Dr. Maya Lin"
                    disabled={createSubmitting}
                  />
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="new-user-email">Email Address</label>
                  <input
                    id="new-user-email"
                    type="email"
                    className="form-input"
                    required
                    value={newUserForm.email}
                    onChange={(e) => setNewUserForm((f) => ({ ...f, email: e.target.value }))}
                    placeholder="clinician@clinic.org"
                    disabled={createSubmitting}
                  />
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="new-user-role">Role</label>
                  <select
                    id="new-user-role"
                    className="form-select"
                    value={newUserForm.role}
                    onChange={(e) => setNewUserForm((f) => ({ ...f, role: e.target.value }))}
                    disabled={createSubmitting}
                  >
                    <option value="physiotherapist">Physiotherapist</option>
                    <option value="therapist">Therapist</option>
                    <option value="patient">Patient</option>
                    <option value="admin">Administrator</option>
                  </select>
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="new-user-password">
                    Initial Password (min 8 characters)
                  </label>
                  <input
                    id="new-user-password"
                    type="password"
                    className="form-input"
                    required
                    minLength={8}
                    value={newUserForm.password}
                    onChange={(e) => setNewUserForm((f) => ({ ...f, password: e.target.value }))}
                    placeholder="Create a secure password"
                    disabled={createSubmitting}
                  />
                </div>

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
                  <Button
                    type="button"
                    variant="outline"
                    size="md"
                    disabled={createSubmitting}
                    onClick={() => setCreateModalOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button type="submit" variant="primary" size="md" disabled={createSubmitting}>
                    {createSubmitting ? 'Creating...' : 'Create Account'}
                  </Button>
                </div>
              </form>
            </div>
          </div>
        )}
      </main>
    </div>
  );
};

export default AdminDashboardPage;

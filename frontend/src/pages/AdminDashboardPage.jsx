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
import {
  AdminConfirmStatusModal,
  AdminEditPatientModal,
  AdminEditTherapistModal,
  AdminPatientProfileModal,
  AdminTherapistCaseloadModal,
} from '../components/admin/AdminModals';
import AdminExercisePanel from '../components/admin/AdminExercisePanel';
import AppointmentScheduler from '../components/appointments/AppointmentScheduler';
import AdminBillingPanel from '../components/billing/AdminBillingPanel';
import ClinicSettingsPanel from '../components/admin/ClinicSettingsPanel';
import AdminReportsPanel from '../components/reports/AdminReportsPanel';
import RegistrationApprovalPanel from '../components/registrations/RegistrationApprovalPanel';
import { useAuth } from '../context/AuthContext';
import {
  assignPatientToTherapist,
  createAdminUser,
  getAdminActivity,
  getAdminAnalytics,
  getAdminClinicSettings,
  getAdminExercises,
  getAdminOverview,
  getAdminPatients,
  getAdminRegistrations,
  getAdminSessions,
  getAdminTherapists,
  getAdminUsers,
  updateAdminPatient,
  updateAdminTherapist,
  updateAdminUser,
} from '../api/client';
import { getDefaultDashboardPage, getRoleDisplayLabel, isAdminRole } from '../utils/roles';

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

const isTherapistActive = (therapist) =>
  Boolean(
    therapist &&
      therapist.is_active &&
      String(therapist.status || 'active').toLowerCase() !== 'inactive'
  );

const EVENT_BADGE_MAP = {
  user_registered: { cls: 'badge-primary', label: 'Account' },
  session_logged: { cls: 'badge-success', label: 'Session' },
  prescription_created: { cls: 'badge-warning', label: 'Prescription' },
};

const AdminDashboardPage = ({ onNavigate, initialTab = 'overview' }) => {
  const { user, isAuthenticated } = useAuth();
  const isAuthorizedAdmin = Boolean(isAuthenticated && isAdminRole(user?.role));

  const [activeTab, setActiveTab] = useState(initialTab);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [feedbackBanner, setFeedbackBanner] = useState(null);

  // Real MongoDB state
  const [overview, setOverview] = useState(null);
  const [clinicAnalytics, setClinicAnalytics] = useState(null);
  const [analyticsPeriod, setAnalyticsPeriod] = useState('weekly');
  const [activities, setActivities] = useState([]);
  const [patients, setPatients] = useState([]);
  const [therapists, setTherapists] = useState([]);
  const [clinicSessions, setClinicSessions] = useState([]);
  const [exercisesData, setExercisesData] = useState({
    exercises: [],
    total: 0,
    active_count: 0,
    inactive_count: 0,
  });
  const [clinicSettings, setClinicSettings] = useState(null);
  const [pendingRegistrationsCount, setPendingRegistrationsCount] = useState(0);
  const [usersData, setUsersData] = useState({ users: [], total: 0, page: 1, page_size: 10 });

  // Filters & pagination
  const [patientSearch, setPatientSearch] = useState('');
  const [patientStatusFilter, setPatientStatusFilter] = useState('all');
  const [therapistSearch, setTherapistSearch] = useState('');
  const [therapistStatusFilter, setTherapistStatusFilter] = useState('all');
  const [sessionSearch, setSessionSearch] = useState('');
  const [sessionStatusFilter, setSessionStatusFilter] = useState('');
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

  // Per-row action state & CRM detail/edit/confirm modals
  const [updatingUserId, setUpdatingUserId] = useState(null);
  const [editUserModal, setEditUserModal] = useState(null);
  const [editUserName, setEditUserName] = useState('');
  const [editSubmitting, setEditSubmitting] = useState(false);
  const [editError, setEditError] = useState(null);
  const [profilePatientModal, setProfilePatientModal] = useState(null);
  const [editPatientModal, setEditPatientModal] = useState(null);
  const [editPatientSubmitting, setEditPatientSubmitting] = useState(false);
  const [editPatientError, setEditPatientError] = useState(null);
  const [editTherapistModal, setEditTherapistModal] = useState(null);
  const [editTherapistSubmitting, setEditTherapistSubmitting] = useState(false);
  const [editTherapistError, setEditTherapistError] = useState(null);
  const [caseloadTherapistModal, setCaseloadTherapistModal] = useState(null);
  const [statusConfirmTarget, setStatusConfirmTarget] = useState(null);

  const showToast = (msg, type = 'success') => {
    setFeedbackBanner({ msg, type });
    setTimeout(() => setFeedbackBanner(null), 4500);
  };

  const loadCoreAdminData = useCallback(async () => {
    const [ovRes, actRes, patRes, therRes, anRes, sessRes, exRes, clinicRes, pendingRegRes] = await Promise.all([
      getAdminOverview(),
      getAdminActivity(20),
      getAdminPatients(),
      getAdminTherapists(),
      getAdminAnalytics(analyticsPeriod).catch(() => null),
      getAdminSessions({ statusFilter: sessionStatusFilter || null, limit: 60 }).catch(() => null),
      getAdminExercises().catch(() => null),
      getAdminClinicSettings().catch(() => null),
      getAdminRegistrations({ statusFilter: 'pending' }).catch(() => null),
    ]);
    setOverview(ovRes);
    setActivities(actRes?.activities || []);
    setPatients(patRes?.patients || []);
    setTherapists(therRes?.therapists || []);
    setClinicAnalytics(anRes);
    setClinicSessions(sessRes?.sessions || []);
    if (exRes) {
      setExercisesData(exRes);
    }
    if (clinicRes) {
      setClinicSettings(clinicRes);
    }
    if (pendingRegRes) {
      setPendingRegistrationsCount(Number(pendingRegRes.total ?? pendingRegRes.registrations?.length ?? 0));
    }
  }, [analyticsPeriod, sessionStatusFilter]);

  const fetchCoreAdminData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      await loadCoreAdminData();
    } catch (err) {
      setError(
        err?.message ||
          'Unable to connect to the clinic database. Please ensure the backend and MongoDB are available.'
      );
    } finally {
      setLoading(false);
    }
  }, [loadCoreAdminData]);

  const loadUsersList = useCallback(async () => {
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
  }, [userPage, userRoleFilter, userStatusFilter, userSearch]);

  const fetchUsersList = useCallback(async () => {
    try {
      await loadUsersList();
    } catch (err) {
      setError(err?.message || 'Unable to load user accounts.');
    }
  }, [loadUsersList]);

  useEffect(() => {
    if (!isAuthorizedAdmin) {
      setLoading(false);
      return undefined;
    }
    let cancelled = false;
    loadCoreAdminData()
      .then(() => {
        if (!cancelled) setError(null);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err?.message ||
              'Unable to connect to the clinic database. Please ensure the backend and MongoDB are available.'
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isAuthorizedAdmin, loadCoreAdminData]);

  useEffect(() => {
    if (!isAuthorizedAdmin) return undefined;
    let cancelled = false;
    loadUsersList().catch((err) => {
      if (!cancelled) {
        setError(err?.message || 'Unable to load user accounts.');
      }
    });
    return () => {
      cancelled = true;
    };
  }, [isAuthorizedAdmin, loadUsersList]);

  const handleRefreshAll = () => {
    fetchCoreAdminData();
    fetchUsersList();
  };

  const openCreateModalWithRole = (defaultRole = 'physiotherapist') => {
    setNewUserForm({ full_name: '', email: '', password: '', role: defaultRole });
    setCreateError(null);
    setCreateModalOpen(true);
  };

  const handleToggleUserStatus = async (targetUser) => {
    if (!targetUser) return;
    const targetId = targetUser.user_id || targetUser.id;
    if (!targetId || targetId === user?.id) return;
    setUpdatingUserId(targetId);
    try {
      const nextActive = !targetUser.is_active;
      const statusPayload = {
        is_active: nextActive,
        status: nextActive ? 'active' : 'inactive',
      };
      if (targetUser.role === 'patient') {
        await updateAdminPatient(targetId, statusPayload);
      } else if (targetUser.role === 'physiotherapist' || targetUser.role === 'therapist') {
        await updateAdminTherapist(targetId, statusPayload);
      } else {
        await updateAdminUser(targetId, statusPayload);
      }
      setStatusConfirmTarget(null);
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

  const handleEditPatientSubmit = async (form) => {
    if (!editPatientModal) return;
    const trimmedName = form.full_name.trim();
    if (trimmedName.length < 2) {
      setEditPatientError('Full name must be at least 2 characters.');
      return;
    }

    setEditPatientSubmitting(true);
    setEditPatientError(null);
    try {
      const updated = await updateAdminPatient(editPatientModal.user_id || editPatientModal.id, {
        full_name: trimmedName,
        ...(form.injury_condition.trim() ? { injury_condition: form.injury_condition.trim() } : {}),
        ...(form.affected_side ? { affected_side: form.affected_side } : {}),
        ...(form.protocol_stage.trim() ? { protocol_stage: form.protocol_stage.trim() } : {}),
      });
      setEditPatientModal(null);
      showToast(`Updated patient profile for ${updated.full_name}.`);
      await Promise.all([fetchCoreAdminData(), fetchUsersList()]);
    } catch (err) {
      setEditPatientError(err?.message || 'Failed to update patient profile.');
    } finally {
      setEditPatientSubmitting(false);
    }
  };

  const handleEditTherapistSubmit = async (form) => {
    if (!editTherapistModal) return;
    const trimmedName = form.full_name.trim();
    if (trimmedName.length < 2) {
      setEditTherapistError('Full name must be at least 2 characters.');
      return;
    }

    setEditTherapistSubmitting(true);
    setEditTherapistError(null);
    try {
      const updated = await updateAdminTherapist(editTherapistModal.user_id || editTherapistModal.id, {
        full_name: trimmedName,
        ...(form.specialty.trim() ? { specialty: form.specialty.trim() } : {}),
        clinic_organization: form.clinic_organization.trim(),
        license_number: form.license_number.trim(),
        ...(form.referral_code && form.referral_code.trim()
          ? { referral_code: form.referral_code.trim().toUpperCase() }
          : {}),
        is_accepting_patients: Boolean(form.is_accepting_patients),
      });
      setEditTherapistModal(null);
      showToast(`Updated clinician profile for ${updated.full_name}.`);
      await Promise.all([fetchCoreAdminData(), fetchUsersList()]);
    } catch (err) {
      setEditTherapistError(err?.message || 'Failed to update clinician profile.');
    } finally {
      setEditTherapistSubmitting(false);
    }
  };

  const handleExportClinicAnalyticsCsv = () => {
    if (!clinicAnalytics) return;
    const rows = [
      ['Metric', 'Value'],
      ['Period', clinicAnalytics.date_range_label || analyticsPeriod],
      ['Total Patients', String(clinicAnalytics.total_patients ?? 0)],
      ['Active Patients in Period', String(clinicAnalytics.active_patients_in_period ?? 0)],
      ['Total Physiotherapists', String(clinicAnalytics.total_physiotherapists ?? 0)],
      ['Completed Sessions', String(clinicAnalytics.completed_sessions_count ?? 0)],
      ['Incomplete Sessions', String(clinicAnalytics.incomplete_sessions_count ?? 0)],
      ['Total Reps Logged', String(clinicAnalytics.total_reps_completed ?? 0)],
      ['Active Prescriptions', String(clinicAnalytics.active_prescriptions_count ?? 0)],
      [
        'Measured Quality Mean',
        clinicAnalytics.measured_form_accuracy_pct != null
          ? `${clinicAnalytics.measured_form_accuracy_pct}%`
          : 'Unavailable',
      ],
    ];
    const csv = rows
      .map((row) => row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(','))
      .join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `clinic-analytics-${analyticsPeriod}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    showToast(`Exported clinic analytics CSV for ${clinicAnalytics.date_range_label || analyticsPeriod}.`);
  };

  const openEditUserModal = (targetUser) => {
    setEditUserModal(targetUser);
    setEditUserName(targetUser.full_name || '');
    setEditError(null);
  };

  const handleEditUserSubmit = async (e) => {
    e.preventDefault();
    if (!editUserModal) return;
    const trimmed = editUserName.trim();
    if (trimmed.length < 2) {
      setEditError('Full name must be at least 2 characters.');
      return;
    }

    setEditSubmitting(true);
    setEditError(null);
    try {
      const updated = await updateAdminUser(editUserModal.id, { full_name: trimmed });
      setEditUserModal(null);
      showToast(`Updated account details for ${updated.full_name}.`);
      await Promise.all([fetchUsersList(), fetchCoreAdminData()]);
    } catch (err) {
      setEditError(err?.message || 'Failed to update user details.');
    } finally {
      setEditSubmitting(false);
    }
  };

  const openAssignModal = (patient) => {
    setAssignModalPatient(patient);
    const currentActiveTherapists = therapists.filter(isTherapistActive);
    const matchedActiveTherapist = currentActiveTherapists.find(
      (t) =>
        t.user_id === patient.assigned_therapist_id ||
        t.therapist_profile_id === patient.assigned_therapist_id
    );
    setSelectedTherapistId(
      matchedActiveTherapist
        ? matchedActiveTherapist.user_id
        : currentActiveTherapists.length > 0
        ? currentActiveTherapists[0].user_id
        : ''
    );
    setAssignCondition(patient.injury_condition || '');
    setAssignError(null);
  };

  const handleAssignSubmit = async (e) => {
    e.preventDefault();
    if (!assignModalPatient) return;

    const patientTargetId = assignModalPatient.user_id || assignModalPatient.id;
    if (!patientTargetId) {
      setAssignError('Selected patient record is missing a valid account ID.');
      return;
    }

    const activeSelection = therapists.find(
      (t) =>
        isTherapistActive(t) &&
        (t.user_id === selectedTherapistId || t.therapist_profile_id === selectedTherapistId)
    );
    if (!selectedTherapistId || !activeSelection) {
      setAssignError('Please select an active physiotherapist.');
      return;
    }

    setAssignSubmitting(true);
    setAssignError(null);
    try {
      const updated = await assignPatientToTherapist(patientTargetId, {
        therapist_user_id: activeSelection.user_id,
        ...(assignCondition.trim() ? { injury_condition: assignCondition.trim() } : {}),
      });
      setPatients((prev) =>
        prev.map((p) => (p.user_id === updated.user_id ? { ...p, ...updated } : p))
      );
      setAssignModalPatient(null);
      showToast(
        `Assigned ${updated.full_name} to ${updated.assigned_therapist_name || activeSelection.full_name}.`
      );
      try {
        await loadCoreAdminData();
      } catch (refreshErr) {
        showToast(
          `Assignment saved, but dashboard refresh failed: ${refreshErr?.message || 'Unable to refresh data.'}`,
          'error'
        );
      }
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
    if (patientStatusFilter === 'active' && !p.is_active) return false;
    if (patientStatusFilter === 'inactive' && p.is_active) return false;
    if (patientStatusFilter === 'unassigned' && p.assigned_therapist_id) return false;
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
    const active = isTherapistActive(t);
    if (therapistStatusFilter === 'active' && !active) return false;
    if (therapistStatusFilter === 'inactive' && active) return false;
    if (!therapistSearch.trim()) return true;
    const term = therapistSearch.toLowerCase();
    return (
      t.full_name?.toLowerCase().includes(term) ||
      t.email?.toLowerCase().includes(term) ||
      t.specialty?.toLowerCase().includes(term) ||
      t.clinic_organization?.toLowerCase().includes(term)
    );
  });

  const filteredSessions = clinicSessions.filter((s) => {
    if (!sessionSearch.trim()) return true;
    const term = sessionSearch.toLowerCase();
    return (
      s.patient_name?.toLowerCase().includes(term) ||
      s.exercise_name?.toLowerCase().includes(term) ||
      s.therapist_name?.toLowerCase().includes(term)
    );
  });

  const activePatientsCount = patients.filter((p) => p.is_active).length;
  const activeTherapists = therapists.filter(isTherapistActive);
  const totalUserPages = Math.max(1, Math.ceil((usersData.total || 0) / (usersData.page_size || 10)));

  const tabs = [
    { id: 'overview', label: 'Overview & Activity' },
    { id: 'registrations', label: 'Pending Approvals', count: pendingRegistrationsCount },
    { id: 'analytics', label: 'Clinic Analytics' },
    { id: 'patients', label: 'Patients & Assignments', count: patients.length },
    { id: 'therapists', label: 'Physiotherapists', count: therapists.length },
    { id: 'appointments', label: 'Appointments' },
    { id: 'billing', label: 'Billing & Payments' },
    { id: 'reports', label: 'Reports & Exports' },
    { id: 'exercises', label: 'Exercise Management', count: exercisesData.total || 0 },
    { id: 'clinic', label: 'Clinic Profile & Settings' },
    { id: 'sessions', label: 'Session Monitor', count: clinicSessions.length },
    { id: 'users', label: 'User Accounts', count: usersData.total || 0 },
  ];

  if (!isAuthorizedAdmin) {
    return (
      <div className="dashboard-layout">
        <Sidebar activePage={getDefaultDashboardPage(user?.role)} onNavigate={onNavigate} />
        <main className="dashboard-content">
          <Card style={{ maxWidth: 520, margin: '40px auto', textAlign: 'center', padding: 32 }}>
            <AlertCircleIcon size={36} style={{ color: 'var(--danger-text)', marginBottom: 12 }} />
            <h2 style={{ margin: '0 0 8px' }}>Administrator Access Required</h2>
            <p style={{ color: 'var(--text-muted)', marginBottom: 20 }}>
              You are not authorized to view the Admin Dashboard.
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

  return (
    <div className="dashboard-layout">
      <Sidebar
        activePage={
          activeTab === 'exercises'
            ? 'admin-exercises'
            : activeTab === 'appointments'
            ? 'admin-appointments'
            : activeTab === 'billing'
            ? 'admin-billing'
            : activeTab === 'clinic'
            ? 'admin-clinic-settings'
            : activeTab === 'reports'
            ? 'admin-reports'
            : 'admin-dashboard'
        }
        onNavigate={onNavigate}
      />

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
                  trend={`${activePatientsCount} active • ${overview.unassigned_patients} unassigned`}
                  trendDirection={overview.unassigned_patients > 0 ? 'neutral' : 'positive'}
                  icon={UserIcon}
                  subtitle={`${activePatientsCount} active patient accounts`}
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Total Physiotherapists"
                  value={String(overview.total_physiotherapists)}
                  unit="Clinicians"
                  trend={`${activeTherapists.length} active clinicians`}
                  trendDirection="positive"
                  icon={StethoscopeIcon}
                  subtitle={`${activeTherapists.length} available physiotherapists`}
                />
              </div>

              <div className="col-3">
                <ProgressCard
                  title="Active Prescriptions"
                  value={String(overview.active_prescriptions)}
                  unit="Active Rx"
                  trend={`${overview.active_users} / ${overview.total_users} active users`}
                  trendDirection="positive"
                  icon={ShieldCheckIcon}
                  subtitle="Active clinic exercise routines"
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
                  subtitle="Logged AI exercise sessions"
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
                          onClick={() => openCreateModalWithRole('physiotherapist')}
                        >
                          Provision Staff or Patient
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          fullWidth
                          icon={UserIcon}
                          onClick={() => setActiveTab('registrations')}
                        >
                          Review Pending Approvals ({pendingRegistrationsCount})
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
                          icon={ActivityIcon}
                          onClick={() => setActiveTab('sessions')}
                        >
                          Monitor Clinic Sessions ({overview.total_sessions})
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

                    <Card
                      title="Clinic Operations Coverage"
                      subtitle="Supported modules vs features requiring backend APIs"
                    >
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: '0.84rem' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                          <span>Patient &amp; Clinician Roster</span>
                          <span className="badge badge-success">Active</span>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                          <span>Session Monitoring &amp; Analytics</span>
                          <span className="badge badge-success">Active</span>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                          <span>Appointment Scheduling</span>
                          <span className="badge badge-success">Active</span>
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                          <span>Clinic Profile &amp; Settings</span>
                          <span className="badge badge-success">Active</span>
                        </div>
                      </div>
                    </Card>
                  </div>
                </div>
              </div>
            )}

            {/* Tab 1b: Patient Registration Approvals */}
            {activeTab === 'registrations' && (
              <RegistrationApprovalPanel
                roleMode="admin"
                onAssignPatient={openAssignModal}
                onChanged={() => Promise.all([loadCoreAdminData(), loadUsersList()])}
                onToast={showToast}
              />
            )}

            {/* Tab 1c: Clinic Rehabilitation Analytics */}
            {activeTab === 'analytics' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
                <Card
                  title={`Clinic Analytics (${clinicAnalytics?.date_range_label || 'Weekly'})`}
                  subtitle="Clinic-wide completed/incomplete sessions, clinician activity, and exercise usage from real MongoDB records"
                  action={
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                      <NavigationTabs
                        tabs={[
                          { id: 'daily', label: 'Daily' },
                          { id: 'weekly', label: 'Weekly' },
                          { id: 'monthly', label: 'Monthly' },
                        ]}
                        activeTab={analyticsPeriod}
                        onTabChange={setAnalyticsPeriod}
                      />
                      {clinicAnalytics && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={handleExportClinicAnalyticsCsv}
                        >
                          Export CSV
                        </Button>
                      )}
                    </div>
                  }
                >
                  {!clinicAnalytics ? (
                    <div style={{ padding: '1.5rem', color: 'var(--text-muted)' }}>
                      Clinic analytics are currently unavailable. Click Refresh to retry.
                    </div>
                  ) : (
                    <>
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 14, marginBottom: 16 }}>
                        <div style={{ padding: '12px', borderRadius: 8, background: 'var(--bg-subtle)' }}>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Completed Sessions</div>
                          <div style={{ fontSize: '1.4rem', fontWeight: 700 }}>{clinicAnalytics.completed_sessions_count}</div>
                        </div>
                        <div style={{ padding: '12px', borderRadius: 8, background: 'var(--bg-subtle)' }}>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Incomplete Sessions</div>
                          <div style={{ fontSize: '1.4rem', fontWeight: 700 }}>{clinicAnalytics.incomplete_sessions_count}</div>
                        </div>
                        <div style={{ padding: '12px', borderRadius: 8, background: 'var(--bg-subtle)' }}>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Active Patients / Clinicians</div>
                          <div style={{ fontSize: '1.4rem', fontWeight: 700 }}>
                            {clinicAnalytics.active_patients_in_period} / {clinicAnalytics.active_physiotherapists_in_period}
                          </div>
                        </div>
                        <div style={{ padding: '12px', borderRadius: 8, background: 'var(--bg-subtle)' }}>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Total Reps Logged</div>
                          <div style={{ fontSize: '1.4rem', fontWeight: 700 }}>{clinicAnalytics.total_reps_completed}</div>
                        </div>
                        <div style={{ padding: '12px', borderRadius: 8, background: 'var(--bg-subtle)' }}>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>Measured Quality Mean</div>
                          <div style={{ fontSize: '1.4rem', fontWeight: 700 }}>
                            {clinicAnalytics.measured_form_accuracy_pct != null
                              ? `${clinicAnalytics.measured_form_accuracy_pct}%`
                              : 'Unavailable'}
                          </div>
                        </div>
                      </div>

                      {clinicAnalytics.unavailable_notices?.length > 0 && (
                        <ul style={{ margin: '0 0 12px', paddingLeft: 18, fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                          {clinicAnalytics.unavailable_notices.map((msg, i) => (
                            <li key={i}>{msg}</li>
                          ))}
                        </ul>
                      )}
                    </>
                  )}
                </Card>

                {clinicAnalytics?.exercise_usage?.length > 0 && (
                  <Card title="Exercise Utilization Breakdown" subtitle="Active shoulder catalog and historical exercise usage">
                    <div className="data-table-wrapper">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Exercise</th>
                            <th>Status</th>
                            <th>Completed / Incomplete</th>
                            <th>Total Reps</th>
                            <th>Active Rx</th>
                            <th>Quality Mean</th>
                          </tr>
                        </thead>
                        <tbody>
                          {clinicAnalytics.exercise_usage.map((ex) => (
                            <tr key={ex.exercise_slug || ex.exercise_name}>
                              <td style={{ fontWeight: 600 }}>{ex.exercise_name}</td>
                              <td>
                                <span className={`badge ${ex.is_active ? 'badge-success' : 'badge-neutral'}`}>
                                  {ex.is_active ? 'Active' : 'Inactive'}
                                </span>
                              </td>
                              <td>{ex.completed_sessions} / {ex.incomplete_sessions}</td>
                              <td>{ex.total_reps}</td>
                              <td>{ex.active_prescriptions_count}</td>
                              <td>
                                {ex.measured_form_accuracy_pct != null
                                  ? `${ex.measured_form_accuracy_pct}%`
                                  : 'Unavailable'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Card>
                )}

                {clinicAnalytics?.therapist_activity?.length > 0 && (
                  <Card title="Physiotherapist Activity Overview" subtitle="Caseloads, active prescriptions, and period sessions">
                    <div className="data-table-wrapper">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Clinician</th>
                            <th>Role</th>
                            <th>Assigned Patients</th>
                            <th>Active Prescriptions</th>
                            <th>Sessions in Period</th>
                          </tr>
                        </thead>
                        <tbody>
                          {clinicAnalytics.therapist_activity.map((t) => (
                            <tr key={t.therapist_user_id}>
                              <td style={{ fontWeight: 600 }}>{t.full_name}</td>
                              <td style={{ textTransform: 'capitalize' }}>{t.role}</td>
                              <td>{t.assigned_patients_count}</td>
                              <td>{t.active_prescriptions_count}</td>
                              <td>{t.sessions_in_period}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Card>
                )}
              </div>
            )}

            {/* Tab 2: Patient Management & Assignment */}
            {activeTab === 'patients' && (
              <Card
                title="Patient Management & Clinician Assignment"
                subtitle="Search patients, inspect session activity, edit permitted details, activate/deactivate, or assign clinicians"
                action={
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                    <input
                      type="text"
                      placeholder="Search patients, condition, clinician..."
                      value={patientSearch}
                      onChange={(e) => setPatientSearch(e.target.value)}
                      className="form-input"
                      style={{ width: 220, padding: '6px 12px', fontSize: '0.84rem' }}
                    />
                    <select
                      aria-label="Filter patients by status"
                      value={patientStatusFilter}
                      onChange={(e) => setPatientStatusFilter(e.target.value)}
                      className="form-select"
                      style={{ width: 140, padding: '6px 10px', fontSize: '0.84rem' }}
                    >
                      <option value="all">All Patients</option>
                      <option value="active">Active Only</option>
                      <option value="unassigned">Unassigned</option>
                      <option value="inactive">Inactive</option>
                    </select>
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => openCreateModalWithRole('patient')}
                    >
                      + Add Patient
                    </Button>
                  </div>
                }
              >
                {filteredPatients.length === 0 ? (
                  <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    {patients.length === 0
                      ? 'No patient accounts found in the database.'
                      : 'No patients match the current search or filter.'}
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
                          <th>Actions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredPatients.map((p) => {
                          const pid = p.user_id || p.id;
                          return (
                            <tr key={pid}>
                              <td>
                                <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>{p.full_name}</div>
                                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{p.email}</div>
                              </td>
                              <td>
                                {p.injury_condition ? (
                                  <>
                                    <div style={{ fontSize: '0.88rem' }}>{p.injury_condition}</div>
                                    <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', textTransform: 'capitalize' }}>
                                      {p.protocol_stage || 'Phase 1'}
                                      {p.affected_side ? ` • ${p.affected_side}` : ''}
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
                                <span
                                  className={`badge ${
                                    p.status === 'pending'
                                      ? 'badge-warning'
                                      : p.status === 'rejected' || !p.is_active
                                      ? 'badge-danger'
                                      : 'badge-success'
                                  }`}
                                >
                                  {p.status === 'pending'
                                    ? 'Pending Approval'
                                    : p.status === 'rejected'
                                    ? 'Rejected'
                                    : p.is_active
                                    ? 'Active'
                                    : 'Inactive'}
                                </span>
                              </td>
                              <td>
                                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => setProfilePatientModal(p)}
                                  >
                                    Profile
                                  </Button>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => {
                                      setEditPatientError(null);
                                      setEditPatientModal(p);
                                    }}
                                  >
                                    Edit
                                  </Button>
                                  <Button
                                    variant="secondary"
                                    size="sm"
                                    disabled={(!p.is_active && p.status !== 'pending') || activeTherapists.length === 0}
                                    onClick={() => openAssignModal(p)}
                                  >
                                    {p.assigned_therapist_id ? 'Reassign' : 'Assign'}
                                  </Button>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    disabled={updatingUserId === pid}
                                    onClick={() => setStatusConfirmTarget({ ...p, role: 'patient' })}
                                  >
                                    {p.is_active ? 'Deactivate' : 'Activate'}
                                  </Button>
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
            )}

            {/* Tab 3: Physiotherapist Management */}
            {activeTab === 'therapists' && (
              <Card
                title="Physiotherapist Directory"
                subtitle="Manage clinician profiles, intake availability, patient caseloads, and access status"
                action={
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                    <input
                      type="text"
                      placeholder="Search physiotherapists..."
                      value={therapistSearch}
                      onChange={(e) => setTherapistSearch(e.target.value)}
                      className="form-input"
                      style={{ width: 200, padding: '6px 12px', fontSize: '0.84rem' }}
                    />
                    <select
                      aria-label="Filter physiotherapists by status"
                      value={therapistStatusFilter}
                      onChange={(e) => setTherapistStatusFilter(e.target.value)}
                      className="form-select"
                      style={{ width: 135, padding: '6px 10px', fontSize: '0.84rem' }}
                    >
                      <option value="all">All Status</option>
                      <option value="active">Active</option>
                      <option value="inactive">Inactive</option>
                    </select>
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => openCreateModalWithRole('physiotherapist')}
                    >
                      + Add Clinician
                    </Button>
                  </div>
                }
              >
                {filteredTherapists.length === 0 ? (
                  <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    {therapists.length === 0
                      ? 'No physiotherapist accounts found. Use "+ Add Clinician" to create one.'
                      : 'No physiotherapists match the current search or filter.'}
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
                          <th>Actions</th>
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
                                {t.referral_code ? ` • Ref: ${t.referral_code}` : ''}
                              </div>
                            </td>
                            <td>
                              <button
                                type="button"
                                className="auth-link-btn"
                                onClick={() => setCaseloadTherapistModal(t)}
                              >
                                <strong>{t.assigned_patients_count}</strong> patients
                              </button>
                            </td>
                            <td>
                              <span className={`badge ${t.is_active ? 'badge-success' : 'badge-danger'}`}>
                                {t.is_active ? 'Active' : 'Inactive'}
                              </span>
                            </td>
                            <td>
                              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => setCaseloadTherapistModal(t)}
                                >
                                  Caseload
                                </Button>
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => {
                                    setEditTherapistError(null);
                                    setEditTherapistModal(t);
                                  }}
                                >
                                  Edit
                                </Button>
                                <Button
                                  variant="outline"
                                  size="sm"
                                  disabled={updatingUserId === t.user_id}
                                  onClick={() => setStatusConfirmTarget(t)}
                                >
                                  {t.is_active ? 'Deactivate' : 'Activate'}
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
            )}

            {/* Tab 4: Clinic Session Monitoring */}
            {activeTab === 'sessions' && (
              <Card
                title="Rehabilitation Session Monitor"
                subtitle="Read-only clinic log of patient exercise sessions and measured quality metrics"
                action={
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <input
                      type="text"
                      placeholder="Search patient, exercise, clinician..."
                      value={sessionSearch}
                      onChange={(e) => setSessionSearch(e.target.value)}
                      className="form-input"
                      style={{ width: 220, padding: '6px 10px', fontSize: '0.84rem' }}
                    />
                    <select
                      aria-label="Filter sessions by completion"
                      value={sessionStatusFilter}
                      onChange={(e) => setSessionStatusFilter(e.target.value)}
                      className="form-select"
                      style={{ width: 150, padding: '6px 10px', fontSize: '0.84rem' }}
                    >
                      <option value="">All Sessions</option>
                      <option value="completed">Completed</option>
                      <option value="incomplete">Incomplete</option>
                    </select>
                  </div>
                }
              >
                {filteredSessions.length === 0 ? (
                  <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                    No stored rehabilitation sessions match the current filters.
                  </div>
                ) : (
                  <div className="data-table-wrapper">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Patient</th>
                          <th>Exercise</th>
                          <th>Reps / Sets</th>
                          <th>Status</th>
                          <th>Measured Quality</th>
                          <th>Peak Angle</th>
                          <th>Logged At</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredSessions.map((s) => (
                          <tr key={s.id}>
                            <td>
                              <div style={{ fontWeight: 600 }}>{s.patient_name}</div>
                              <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
                                {s.therapist_name ? `Clinician: ${s.therapist_name}` : 'Unassigned'}
                              </div>
                            </td>
                            <td style={{ fontWeight: 500 }}>{s.exercise_name}</td>
                            <td>
                              {s.reps_completed} reps • {s.sets_completed} sets
                            </td>
                            <td>
                              <span className={`badge ${s.is_incomplete ? 'badge-warning' : 'badge-success'}`}>
                                {s.is_incomplete ? 'Incomplete' : 'Completed'}
                              </span>
                            </td>
                            <td>
                              {s.average_form_accuracy_pct != null
                                ? `${s.average_form_accuracy_pct}%`
                                : 'Unavailable'}
                            </td>
                            <td>
                              {s.peak_angle_degrees != null ? `${s.peak_angle_degrees}°` : 'Unavailable'}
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
                                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                                    <Button
                                      variant="outline"
                                      size="sm"
                                      onClick={() => openEditUserModal(u)}
                                    >
                                      Edit
                                    </Button>
                                    <Button
                                      variant={u.is_active ? 'outline' : 'secondary'}
                                      size="sm"
                                      disabled={isSelf || updatingUserId === u.id}
                                      onClick={() => setStatusConfirmTarget(u)}
                                    >
                                      {updatingUserId === u.id
                                        ? 'Updating...'
                                        : u.is_active
                                        ? 'Deactivate'
                                        : 'Activate'}
                                    </Button>
                                  </div>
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

            {/* Tab 7: Exercise Catalogue Management */}
            {activeTab === 'exercises' && (
              <AdminExercisePanel
                exercisesData={exercisesData}
                loading={loading}
                onReload={fetchCoreAdminData}
                onToast={showToast}
              />
            )}

            {/* Tab 8: Clinic Appointment Scheduling */}
            {activeTab === 'appointments' && (
              <AppointmentScheduler
                roleMode="admin"
                patients={patients}
                therapists={therapists}
                clinicSettings={clinicSettings}
                onToast={showToast}
              />
            )}

            {/* Tab 9: Clinic Billing & Payment Management */}
            {activeTab === 'billing' && (
              <AdminBillingPanel
                patients={patients}
                clinicSettings={clinicSettings}
                onToast={showToast}
              />
            )}

            {/* Tab 10: Clinic Profile & Settings */}
            {activeTab === 'clinic' && (
              <ClinicSettingsPanel
                key={clinicSettings?.updated_at || 'clinic-settings'}
                initialSettings={clinicSettings}
                onSaved={(updated) => setClinicSettings(updated)}
                onReload={fetchCoreAdminData}
                onToast={showToast}
              />
            )}

            {/* Tab 11: Advanced Reports & Multi-Format Exports */}
            {activeTab === 'reports' && (
              <AdminReportsPanel onToast={showToast} />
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

        {/* Edit User Details Modal */}
        {editUserModal && (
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
                maxWidth: 440,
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
                    Edit User Details
                  </h3>
                  <p style={{ margin: '2px 0 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                    {editUserModal.email} • {getRoleDisplayLabel(editUserModal.role)}
                  </p>
                </div>
                <button
                  type="button"
                  aria-label="Close modal"
                  onClick={() => setEditUserModal(null)}
                  style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
                >
                  <CloseIcon size={20} />
                </button>
              </div>

              <form onSubmit={handleEditUserSubmit} style={{ padding: '20px 22px' }}>
                {editError && (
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
                    {editError}
                  </div>
                )}

                <div className="form-group">
                  <label className="form-label" htmlFor="edit-user-name">Full Name</label>
                  <input
                    id="edit-user-name"
                    type="text"
                    className="form-input"
                    required
                    minLength={2}
                    value={editUserName}
                    onChange={(e) => setEditUserName(e.target.value)}
                    disabled={editSubmitting}
                  />
                </div>

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
                  <Button
                    type="button"
                    variant="outline"
                    size="md"
                    disabled={editSubmitting}
                    onClick={() => setEditUserModal(null)}
                  >
                    Cancel
                  </Button>
                  <Button type="submit" variant="primary" size="md" disabled={editSubmitting}>
                    {editSubmitting ? 'Saving...' : 'Save Changes'}
                  </Button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Phase 18 Clinic CRM Modals */}
        {profilePatientModal && (
          <AdminPatientProfileModal
            key={`profile-${profilePatientModal.user_id || profilePatientModal.id}`}
            patient={profilePatientModal}
            formatTimestamp={formatTimestamp}
            canAssign={profilePatientModal.is_active && activeTherapists.length > 0}
            onClose={() => setProfilePatientModal(null)}
            onOpenEdit={() => {
              const target = profilePatientModal;
              setProfilePatientModal(null);
              setEditPatientError(null);
              setEditPatientModal(target);
            }}
            onOpenAssign={() => {
              const target = profilePatientModal;
              setProfilePatientModal(null);
              openAssignModal(target);
            }}
          />
        )}

        {editPatientModal && (
          <AdminEditPatientModal
            key={`edit-pat-${editPatientModal.user_id || editPatientModal.id}`}
            patient={editPatientModal}
            submitting={editPatientSubmitting}
            error={editPatientError}
            onClose={() => setEditPatientModal(null)}
            onSubmit={handleEditPatientSubmit}
          />
        )}

        {editTherapistModal && (
          <AdminEditTherapistModal
            key={`edit-pt-${editTherapistModal.user_id || editTherapistModal.id}`}
            therapist={editTherapistModal}
            submitting={editTherapistSubmitting}
            error={editTherapistError}
            onClose={() => setEditTherapistModal(null)}
            onSubmit={handleEditTherapistSubmit}
          />
        )}

        {caseloadTherapistModal && (
          <AdminTherapistCaseloadModal
            key={`caseload-${caseloadTherapistModal.user_id}`}
            therapist={caseloadTherapistModal}
            patients={patients}
            onClose={() => setCaseloadTherapistModal(null)}
            onReassignPatient={(pat) => {
              setCaseloadTherapistModal(null);
              openAssignModal(pat);
            }}
          />
        )}

        {statusConfirmTarget && (
          <AdminConfirmStatusModal
            target={statusConfirmTarget}
            submitting={updatingUserId === (statusConfirmTarget.user_id || statusConfirmTarget.id)}
            onCancel={() => setStatusConfirmTarget(null)}
            onConfirm={() => handleToggleUserStatus(statusConfirmTarget)}
          />
        )}
      </main>
    </div>
  );
};

export default AdminDashboardPage;

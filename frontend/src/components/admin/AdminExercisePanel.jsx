import React, { useMemo, useState } from 'react';
import {
  ActivityIcon,
  AlertCircleIcon,
  CheckCircleIcon,
  CloseIcon,
  DumbbellIcon,
  RefreshIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import ProgressCard from '../progress/ProgressCard';
import {
  createAdminExercise,
  updateAdminExercise,
  updateAdminExerciseStatus,
} from '../../api/client';

const TARGET_JOINTS = [
  { value: 'shoulder', label: 'Shoulder' },
  { value: 'knee', label: 'Knee' },
  { value: 'spine_lumbar', label: 'Lumbar Spine' },
  { value: 'hip', label: 'Hip' },
  { value: 'ankle', label: 'Ankle' },
  { value: 'elbow', label: 'Elbow' },
];

const DIFFICULTIES = [
  { value: 'gentle', label: 'Gentle' },
  { value: 'moderate', label: 'Moderate' },
  { value: 'advanced', label: 'Advanced' },
];

const SIDE_OPTIONS = [
  { value: 'left', label: 'Left' },
  { value: 'right', label: 'Right' },
  { value: 'both', label: 'Both / Bilateral' },
];

function slugifyName(text) {
  return String(text || '')
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64);
}

function formatDateLabel(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' });
}

function formatJointLabel(joint) {
  const match = TARGET_JOINTS.find((j) => j.value === joint);
  if (match) return match.label;
  return String(joint || 'Unknown')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function getDifficultyBadge(difficulty) {
  const norm = String(difficulty || 'gentle').toLowerCase();
  if (norm === 'gentle') return <span className="badge badge-success">Gentle</span>;
  if (norm === 'moderate') return <span className="badge badge-warning">Moderate</span>;
  if (norm === 'advanced') return <span className="badge badge-danger">Advanced</span>;
  return <span className="badge badge-neutral">{difficulty}</span>;
}

function buildInitialForm(exercise = null) {
  if (!exercise) {
    return {
      name: '',
      slug: '',
      slugManuallyEdited: false,
      category: 'Shoulder & Neck',
      target_joint: 'shoulder',
      difficulty: 'gentle',
      description: '',
      technique_tips_text: '',
      safety_precautions_text: '',
      default_sets: 3,
      default_reps: 10,
      target_angle_min: 0,
      target_angle_max: 90,
      target_hold_seconds: '',
      supported_sides: ['left', 'right'],
      media_url: '',
      is_active: false,
    };
  }
  return {
    name: exercise.name || '',
    slug: exercise.slug || '',
    slugManuallyEdited: true,
    category: exercise.category || 'Shoulder & Neck',
    target_joint: exercise.target_joint || 'shoulder',
    difficulty: String(exercise.difficulty || 'gentle').toLowerCase(),
    description: exercise.description || '',
    technique_tips_text: Array.isArray(exercise.technique_tips)
      ? exercise.technique_tips.join('\n')
      : '',
    safety_precautions_text: Array.isArray(exercise.safety_precautions)
      ? exercise.safety_precautions.join('\n')
      : '',
    default_sets: exercise.default_sets ?? 3,
    default_reps: exercise.default_reps ?? 10,
    target_angle_min: exercise.target_angle_min ?? '',
    target_angle_max: exercise.target_angle_max ?? '',
    target_hold_seconds: exercise.target_hold_seconds ?? '',
    supported_sides:
      Array.isArray(exercise.supported_sides) && exercise.supported_sides.length > 0
        ? exercise.supported_sides
        : ['left', 'right'],
    media_url: exercise.media_url || '',
    is_active: Boolean(exercise.is_active),
  };
}

function ModalDialog({ title, subtitle, onClose, maxWidth = 620, children }) {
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

const AdminExercisePanel = ({
  exercisesData,
  loading = false,
  onReload,
  onToast,
}) => {
  const exercises = useMemo(
    () => (Array.isArray(exercisesData?.exercises) ? exercisesData.exercises : []),
    [exercisesData]
  );

  const [searchTerm, setSearchTerm] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [difficultyFilter, setDifficultyFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  const [formMode, setFormMode] = useState(null); // 'create' | 'edit' | null
  const [editingExercise, setEditingExercise] = useState(null);
  const [formState, setFormState] = useState(() => buildInitialForm(null));
  const [formError, setFormError] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  const [confirmStatusTarget, setConfirmStatusTarget] = useState(null);
  const [togglingId, setTogglingId] = useState(null);

  const totalCount = exercisesData?.total ?? exercises.length;
  const activeCount =
    exercisesData?.active_count ?? exercises.filter((ex) => Boolean(ex.is_active)).length;
  const inactiveCount =
    exercisesData?.inactive_count ?? Math.max(0, totalCount - activeCount);
  const aiReadyCount = exercises.filter((ex) => Boolean(ex.ai_configured)).length;

  const categoryOptions = useMemo(() => {
    const unique = new Set();
    exercises.forEach((ex) => {
      if (ex.category) unique.add(ex.category);
    });
    return Array.from(unique).sort();
  }, [exercises]);

  const filteredExercises = useMemo(() => {
    return exercises.filter((ex) => {
      if (statusFilter === 'active' && !ex.is_active) return false;
      if (statusFilter === 'inactive' && ex.is_active) return false;
      if (
        difficultyFilter !== 'all' &&
        String(ex.difficulty || '').toLowerCase() !== difficultyFilter
      ) {
        return false;
      }
      if (categoryFilter !== 'all' && ex.category !== categoryFilter) return false;
      if (!searchTerm.trim()) return true;
      const q = searchTerm.trim().toLowerCase();
      return (
        String(ex.name || '').toLowerCase().includes(q) ||
        String(ex.slug || '').toLowerCase().includes(q) ||
        String(ex.category || '').toLowerCase().includes(q) ||
        String(ex.target_joint || '').toLowerCase().includes(q) ||
        String(ex.description || '').toLowerCase().includes(q)
      );
    });
  }, [exercises, statusFilter, difficultyFilter, categoryFilter, searchTerm]);

  const openCreateModal = () => {
    setFormMode('create');
    setEditingExercise(null);
    setFormState(buildInitialForm(null));
    setFormError(null);
  };

  const openEditModal = (exercise) => {
    setFormMode('edit');
    setEditingExercise(exercise);
    setFormState(buildInitialForm(exercise));
    setFormError(null);
  };

  const closeFormModal = () => {
    if (submitting) return;
    setFormMode(null);
    setEditingExercise(null);
    setFormError(null);
  };

  const toggleSupportedSide = (sideVal) => {
    setFormState((prev) => {
      const current = Array.isArray(prev.supported_sides) ? prev.supported_sides : [];
      const exists = current.includes(sideVal);
      const next = exists ? current.filter((s) => s !== sideVal) : [...current, sideVal];
      return {
        ...prev,
        supported_sides: next,
      };
    });
  };

  const parseNumericField = (raw) => {
    if (raw === '' || raw === null || raw === undefined) return null;
    const n = Number(raw);
    return Number.isFinite(n) ? n : null;
  };

  const handleFormSubmit = async (e) => {
    e.preventDefault();
    setFormError(null);

    const trimmedName = formState.name.trim();
    const trimmedSlug = formState.slug.trim().toLowerCase();
    const trimmedDesc = formState.description.trim();
    const trimmedCat = formState.category.trim();

    if (trimmedName.length < 2) {
      setFormError('Exercise name must be at least 2 characters.');
      return;
    }
    if (formMode === 'create' && !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(trimmedSlug)) {
      setFormError('Slug must use lowercase letters, numbers, and hyphens only (e.g., scapular-wall-slide).');
      return;
    }
    if (!trimmedCat) {
      setFormError('Exercise category is required.');
      return;
    }
    if (trimmedDesc.length < 5) {
      setFormError('Please enter a short clinical description (at least 5 characters).');
      return;
    }
    if (!Array.isArray(formState.supported_sides) || formState.supported_sides.length === 0) {
      setFormError('Select at least one supported affected side.');
      return;
    }

    const parsedMin = parseNumericField(formState.target_angle_min);
    const parsedMax = parseNumericField(formState.target_angle_max);
    if (parsedMin != null && parsedMax != null && parsedMax <= parsedMin) {
      setFormError('Target maximum angle must be greater than target minimum angle.');
      return;
    }

    const tips = formState.technique_tips_text
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean);
    const precautions = formState.safety_precautions_text
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean);

    const sharedPayload = {
      name: trimmedName,
      category: trimmedCat,
      target_joint: formState.target_joint,
      difficulty: formState.difficulty,
      description: trimmedDesc,
      technique_tips: tips,
      safety_precautions: precautions,
      default_sets: Math.max(1, Number(formState.default_sets) || 3),
      default_reps: Math.max(1, Number(formState.default_reps) || 10),
      target_angle_min: parsedMin,
      target_angle_max: parsedMax,
      target_hold_seconds: parseNumericField(formState.target_hold_seconds),
      supported_sides: formState.supported_sides,
      media_url: formState.media_url.trim() || null,
    };

    setSubmitting(true);
    try {
      if (formMode === 'create') {
        const created = await createAdminExercise({
          ...sharedPayload,
          slug: trimmedSlug,
          is_active: Boolean(formState.is_active),
        });
        onToast?.(
          `Added "${created.name}" to the exercise catalogue (${
            created.is_active ? 'Active' : 'Inactive'
          }).`
        );
      } else if (editingExercise) {
        const updated = await updateAdminExercise(editingExercise.id, sharedPayload);
        onToast?.(`Updated "${updated.name}" catalogue settings.`);
      }
      setFormMode(null);
      setEditingExercise(null);
      await onReload?.();
    } catch (err) {
      setFormError(err?.message || 'Failed to save exercise changes.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmToggleStatus = async () => {
    if (!confirmStatusTarget) return;
    const { exercise, nextActive } = confirmStatusTarget;
    setTogglingId(exercise.id);
    try {
      const updated = await updateAdminExerciseStatus(exercise.id, nextActive);
      onToast?.(
        `${updated.name} is now ${updated.is_active ? 'Active' : 'Inactive'}. Existing prescriptions and session records remain preserved.`
      );
      setConfirmStatusTarget(null);
      await onReload?.();
    } catch (err) {
      onToast?.(err?.message || 'Failed to update exercise status.', 'error');
    } finally {
      setTogglingId(null);
    }
  };

  return (
    <div className="admin-exercise-panel">
      {/* Summary Metric Cards */}
      <div className="dashboard-grid" style={{ marginBottom: 20 }}>
        <div className="col-3">
          <ProgressCard
            title="Total Exercises"
            value={String(totalCount)}
            unit="Catalogue"
            trend={`${aiReadyCount} AI pose-configured`}
            trendDirection="positive"
            icon={DumbbellIcon}
            subtitle="All seeded & custom protocols"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Active Exercises"
            value={String(activeCount)}
            unit="Available"
            trend="Visible to clinicians & patients"
            trendDirection="positive"
            icon={CheckCircleIcon}
            subtitle="Prescribable in clinic portal"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Inactive Exercises"
            value={String(inactiveCount)}
            unit="Paused"
            trend="Historical sessions preserved"
            trendDirection="neutral"
            icon={AlertCircleIcon}
            subtitle="Hidden from new prescriptions"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="AI Pose Ready"
            value={String(aiReadyCount)}
            unit="Tracked"
            trend={`${Math.max(0, totalCount - aiReadyCount)} awaiting AI rules`}
            trendDirection={aiReadyCount > 0 ? 'positive' : 'neutral'}
            icon={ActivityIcon}
            subtitle="Registered MediaPipe definitions"
          />
        </div>
      </div>

      {/* Main Exercise Catalogue Card */}
      <Card
        title="Exercise Catalogue Management"
        subtitle="Control which rehabilitation exercises are active, update clinical parameters, or add new protocols without losing patient history"
        action={
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Button variant="outline" size="sm" icon={RefreshIcon} onClick={onReload}>
              Refresh
            </Button>
            <Button variant="primary" size="sm" icon={DumbbellIcon} onClick={openCreateModal}>
              + Add Exercise
            </Button>
          </div>
        }
      >
        {/* Filter Bar */}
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
            aria-label="Search exercises"
            placeholder="Search name, slug, joint, or description..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="form-input"
            style={{ flex: '1 1 220px', padding: '7px 12px', fontSize: '0.86rem' }}
          />
          <select
            aria-label="Filter by category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="form-select"
            style={{ width: 175, padding: '7px 10px', fontSize: '0.86rem' }}
          >
            <option value="all">All Categories</option>
            {categoryOptions.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by difficulty"
            value={difficultyFilter}
            onChange={(e) => setDifficultyFilter(e.target.value)}
            className="form-select"
            style={{ width: 150, padding: '7px 10px', fontSize: '0.86rem' }}
          >
            <option value="all">All Difficulties</option>
            {DIFFICULTIES.map((d) => (
              <option key={d.value} value={d.value}>
                {d.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="form-select"
            style={{ width: 145, padding: '7px 10px', fontSize: '0.86rem' }}
          >
            <option value="all">All Statuses</option>
            <option value="active">Active Only</option>
            <option value="inactive">Inactive Only</option>
          </select>
        </div>

        {loading ? (
          <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Loading exercise catalogue from database...
          </div>
        ) : filteredExercises.length === 0 ? (
          <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            {exercises.length === 0
              ? 'No exercises found in the database catalogue.'
              : 'No exercises match the selected search or filters.'}
          </div>
        ) : (
          <div className="data-table-wrapper">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Exercise &amp; AI Tracking</th>
                  <th>Category</th>
                  <th>Target Body Part</th>
                  <th>Difficulty</th>
                  <th>Description &amp; Prescription Defaults</th>
                  <th>Status</th>
                  <th>Updated</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredExercises.map((ex) => {
                  const isBusy = togglingId === ex.id;
                  return (
                    <tr key={ex.id || ex.slug}>
                      <td style={{ minWidth: 210 }}>
                        <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>{ex.name}</div>
                        <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 2 }}>
                          <code>{ex.slug}</code>
                        </div>
                        <div style={{ marginTop: 6 }}>
                          {ex.ai_configured ? (
                            <span className="badge badge-primary">AI Pose Ready</span>
                          ) : (
                            <span className="badge badge-warning">Requires AI Configuration</span>
                          )}
                        </div>
                      </td>
                      <td>
                        <span className="badge badge-neutral">{ex.category}</span>
                      </td>
                      <td>{formatJointLabel(ex.target_joint)}</td>
                      <td>{getDifficultyBadge(ex.difficulty)}</td>
                      <td style={{ maxWidth: 300 }}>
                        <p style={{ margin: '0 0 4px', fontSize: '0.84rem', color: 'var(--text-main)' }}>
                          {ex.description}
                        </p>
                        <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                          {ex.default_sets ?? 3} sets × {ex.default_reps ?? 10} reps
                          {ex.target_angle_max != null ? ` • Target ${ex.target_angle_max}°` : ''}
                        </div>
                      </td>
                      <td>
                        <span className={`badge ${ex.is_active ? 'badge-success' : 'badge-neutral'}`}>
                          {ex.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                      <td style={{ fontSize: '0.82rem', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>
                        {formatDateLabel(ex.updated_at || ex.created_at)}
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openEditModal(ex)}
                            disabled={isBusy}
                          >
                            Edit
                          </Button>
                          <Button
                            variant={ex.is_active ? 'danger' : 'primary'}
                            size="sm"
                            disabled={isBusy}
                            onClick={() =>
                              setConfirmStatusTarget({
                                exercise: ex,
                                nextActive: !ex.is_active,
                              })
                            }
                          >
                            {isBusy ? 'Saving...' : ex.is_active ? 'Deactivate' : 'Activate'}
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

      {/* Add / Edit Exercise Modal */}
      {formMode && (
        <ModalDialog
          title={formMode === 'create' ? 'Add Exercise to Catalogue' : `Edit Exercise: ${editingExercise?.name || ''}`}
          subtitle={
            formMode === 'create'
              ? 'Define clinical parameters, sets/reps, safety precautions, and activation state.'
              : 'Update clinical parameters and metadata. Exercise slug remains locked to preserve patient history.'
          }
          maxWidth={680}
          onClose={closeFormModal}
        >
          {formError && (
            <div
              style={{
                padding: '10px 14px',
                marginBottom: 14,
                borderRadius: 'var(--radius-md)',
                background: 'var(--danger-bg)',
                border: '1px solid var(--danger-border)',
                color: 'var(--danger-text)',
                fontSize: '0.86rem',
              }}
            >
              {formError}
            </div>
          )}

          {formMode === 'create' && (
            <div
              style={{
                padding: '10px 14px',
                marginBottom: 14,
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-subtle)',
                border: '1px solid var(--border-subtle)',
                fontSize: '0.82rem',
                color: 'var(--text-muted)',
              }}
            >
              <strong>AI Pose Tracking Notice:</strong> Only slugs registered in the frontend MediaPipe analyzer
              (such as <code>shoulder-abduction-scapular</code> or <code>shoulder-external-rotation</code>) support
              live joint-angle coaching. Custom slugs will be marked <strong>Requires AI Configuration</strong> until
              pose rules are registered.
            </div>
          )}

          <form onSubmit={handleFormSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              <div>
                <label className="form-label" htmlFor="ex-name-input">
                  Exercise Name *
                </label>
                <input
                  id="ex-name-input"
                  type="text"
                  className="form-input"
                  required
                  value={formState.name}
                  onChange={(e) => {
                    const nextName = e.target.value;
                    setFormState((prev) => ({
                      ...prev,
                      name: nextName,
                      slug:
                        formMode === 'create' && !prev.slugManuallyEdited
                          ? slugifyName(nextName)
                          : prev.slug,
                    }));
                  }}
                  placeholder="e.g., Scapular Wall Slide"
                />
              </div>

              <div>
                <label className="form-label" htmlFor="ex-slug-input">
                  Unique Slug {formMode === 'edit' ? '(Locked)' : '*'}
                </label>
                <input
                  id="ex-slug-input"
                  type="text"
                  className="form-input"
                  required
                  disabled={formMode === 'edit'}
                  value={formState.slug}
                  onChange={(e) =>
                    setFormState((prev) => ({
                      ...prev,
                      slug: slugifyName(e.target.value),
                      slugManuallyEdited: true,
                    }))
                  }
                  placeholder="e.g., scapular-wall-slide"
                />
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 12 }}>
              <div>
                <label className="form-label" htmlFor="ex-category-input">
                  Category *
                </label>
                <input
                  id="ex-category-input"
                  type="text"
                  className="form-input"
                  required
                  value={formState.category}
                  onChange={(e) => setFormState((prev) => ({ ...prev, category: e.target.value }))}
                  placeholder="Shoulder & Neck"
                />
              </div>

              <div>
                <label className="form-label" htmlFor="ex-joint-select">
                  Target Body Part *
                </label>
                <select
                  id="ex-joint-select"
                  className="form-select"
                  value={formState.target_joint}
                  onChange={(e) => setFormState((prev) => ({ ...prev, target_joint: e.target.value }))}
                >
                  {TARGET_JOINTS.map((j) => (
                    <option key={j.value} value={j.value}>
                      {j.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="form-label" htmlFor="ex-difficulty-select">
                  Difficulty Level *
                </label>
                <select
                  id="ex-difficulty-select"
                  className="form-select"
                  value={formState.difficulty}
                  onChange={(e) => setFormState((prev) => ({ ...prev, difficulty: e.target.value }))}
                >
                  {DIFFICULTIES.map((d) => (
                    <option key={d.value} value={d.value}>
                      {d.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="form-label" htmlFor="ex-desc-input">
                Clinical Description *
              </label>
              <textarea
                id="ex-desc-input"
                className="form-input"
                rows={2}
                required
                value={formState.description}
                onChange={(e) => setFormState((prev) => ({ ...prev, description: e.target.value }))}
                placeholder="Describe movement purpose and target posture..."
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 12 }}>
              <div>
                <label className="form-label" htmlFor="ex-sets-input">
                  Default Sets
                </label>
                <input
                  id="ex-sets-input"
                  type="number"
                  min={1}
                  max={20}
                  className="form-input"
                  value={formState.default_sets}
                  onChange={(e) => setFormState((prev) => ({ ...prev, default_sets: e.target.value }))}
                />
              </div>
              <div>
                <label className="form-label" htmlFor="ex-reps-input">
                  Default Reps
                </label>
                <input
                  id="ex-reps-input"
                  type="number"
                  min={1}
                  max={100}
                  className="form-input"
                  value={formState.default_reps}
                  onChange={(e) => setFormState((prev) => ({ ...prev, default_reps: e.target.value }))}
                />
              </div>
              <div>
                <label className="form-label" htmlFor="ex-angle-min-input">
                  Min Angle (°)
                </label>
                <input
                  id="ex-angle-min-input"
                  type="number"
                  step="0.5"
                  min={0}
                  max={360}
                  className="form-input"
                  value={formState.target_angle_min}
                  onChange={(e) => setFormState((prev) => ({ ...prev, target_angle_min: e.target.value }))}
                />
              </div>
              <div>
                <label className="form-label" htmlFor="ex-angle-max-input">
                  Target Max (°)
                </label>
                <input
                  id="ex-angle-max-input"
                  type="number"
                  step="0.5"
                  min={0}
                  max={360}
                  className="form-input"
                  value={formState.target_angle_max}
                  onChange={(e) => setFormState((prev) => ({ ...prev, target_angle_max: e.target.value }))}
                />
              </div>
              <div>
                <label className="form-label" htmlFor="ex-hold-input">
                  Hold (sec)
                </label>
                <input
                  id="ex-hold-input"
                  type="number"
                  min={0}
                  max={60}
                  className="form-input"
                  value={formState.target_hold_seconds}
                  onChange={(e) => setFormState((prev) => ({ ...prev, target_hold_seconds: e.target.value }))}
                  placeholder="Optional"
                />
              </div>
            </div>

            <div>
              <span className="form-label" style={{ display: 'block', marginBottom: 6 }}>
                Supported Affected Side(s) *
              </span>
              <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
                {SIDE_OPTIONS.map((opt) => (
                  <label
                    key={opt.value}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: '0.88rem', cursor: 'pointer' }}
                  >
                    <input
                      type="checkbox"
                      checked={formState.supported_sides.includes(opt.value)}
                      onChange={() => toggleSupportedSide(opt.value)}
                    />
                    <span>{opt.label}</span>
                  </label>
                ))}
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              <div>
                <label className="form-label" htmlFor="ex-tips-input">
                  Step-by-Step Instructions (one per line)
                </label>
                <textarea
                  id="ex-tips-input"
                  className="form-input"
                  rows={3}
                  value={formState.technique_tips_text}
                  onChange={(e) => setFormState((prev) => ({ ...prev, technique_tips_text: e.target.value }))}
                  placeholder="Keep elbow straight&#10;Raise slowly without shrugging"
                />
              </div>
              <div>
                <label className="form-label" htmlFor="ex-precautions-input">
                  Safety Precautions (one per line)
                </label>
                <textarea
                  id="ex-precautions-input"
                  className="form-input"
                  rows={3}
                  value={formState.safety_precautions_text}
                  onChange={(e) => setFormState((prev) => ({ ...prev, safety_precautions_text: e.target.value }))}
                  placeholder="Stop if sharp shoulder pain occurs"
                />
              </div>
            </div>

            <div>
              <label className="form-label" htmlFor="ex-media-input">
                Demonstration Media URL (Optional)
              </label>
              <input
                id="ex-media-input"
                type="url"
                className="form-input"
                value={formState.media_url}
                onChange={(e) => setFormState((prev) => ({ ...prev, media_url: e.target.value }))}
                placeholder="https://..."
              />
            </div>

            {formMode === 'create' && (
              <label
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '10px 12px',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--bg-subtle)',
                  cursor: 'pointer',
                  fontSize: '0.88rem',
                }}
              >
                <input
                  type="checkbox"
                  checked={Boolean(formState.is_active)}
                  onChange={(e) => setFormState((prev) => ({ ...prev, is_active: e.target.checked }))}
                />
                <span>
                  Publish as <strong>Active</strong> immediately (available for physiotherapist prescriptions)
                </span>
              </label>
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, paddingTop: 6 }}>
              <Button variant="outline" size="md" onClick={closeFormModal} disabled={submitting}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" size="md" disabled={submitting}>
                {submitting
                  ? 'Saving...'
                  : formMode === 'create'
                  ? 'Create Exercise'
                  : 'Save Changes'}
              </Button>
            </div>
          </form>
        </ModalDialog>
      )}

      {/* Activate / Deactivate Confirmation Modal */}
      {confirmStatusTarget && (
        <ModalDialog
          title={
            confirmStatusTarget.nextActive
              ? `Activate ${confirmStatusTarget.exercise.name}?`
              : `Deactivate ${confirmStatusTarget.exercise.name}?`
          }
          subtitle={`Catalogue slug: ${confirmStatusTarget.exercise.slug}`}
          maxWidth={480}
          onClose={() => !togglingId && setConfirmStatusTarget(null)}
        >
          <p style={{ margin: '0 0 12px', fontSize: '0.9rem', color: 'var(--text-main)', lineHeight: 1.55 }}>
            {confirmStatusTarget.nextActive
              ? 'Activating this exercise makes it available in the Physiotherapist Prescription selector and active exercise catalogue.'
              : 'Deactivating this exercise hides it from new prescriptions and blocks patients from starting new sessions for it.'}
          </p>

          {!confirmStatusTarget.nextActive ? (
            <div
              style={{
                padding: '10px 12px',
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-subtle)',
                border: '1px solid var(--border-subtle)',
                fontSize: '0.84rem',
                color: 'var(--text-muted)',
                marginBottom: 16,
              }}
            >
              Existing prescriptions, completed rehabilitation sessions, and analytics history remain completely intact.
            </div>
          ) : (
            !confirmStatusTarget.exercise.ai_configured && (
              <div
                style={{
                  padding: '10px 12px',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--warning-bg, #fff7ed)',
                  border: '1px solid var(--warning-border, #fed7aa)',
                  fontSize: '0.84rem',
                  color: 'var(--text-main)',
                  marginBottom: 16,
                }}
              >
                This exercise is marked <strong>Requires AI Configuration</strong>. Clinicians can reference it,
                but patients cannot run automated MediaPipe tracking until pose logic is registered for{' '}
                <code>{confirmStatusTarget.exercise.slug}</code>.
              </div>
            )
          )}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
            <Button
              variant="outline"
              size="md"
              onClick={() => setConfirmStatusTarget(null)}
              disabled={Boolean(togglingId)}
            >
              Cancel
            </Button>
            <Button
              variant={confirmStatusTarget.nextActive ? 'primary' : 'danger'}
              size="md"
              onClick={handleConfirmToggleStatus}
              disabled={Boolean(togglingId)}
            >
              {togglingId
                ? 'Updating...'
                : confirmStatusTarget.nextActive
                ? 'Confirm Activate'
                : 'Confirm Deactivate'}
            </Button>
          </div>
        </ModalDialog>
      )}
    </div>
  );
};

export default AdminExercisePanel;

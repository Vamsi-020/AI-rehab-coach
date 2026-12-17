import React, { useState, useEffect } from 'react';
import {
  CloseIcon,
  CheckCircleIcon,
  AlertCircleIcon,
  DumbbellIcon,
} from '../common/Icons';

import Button from '../common/Button';
import { createPrescription, updatePrescription } from '../../api/client';
import { isExerciseActive } from '../../services/exerciseDefinitions';

const DEFAULT_ACTIVE_EXERCISES = [
  { slug: 'shoulder-abduction-scapular', name: 'Shoulder Abduction (Scapular Plane)', target_joint: 'shoulder' },
  { slug: 'shoulder-external-rotation', name: 'Shoulder External Rotation', target_joint: 'shoulder' },
];

const SIDE_OPTIONS = [
  { value: 'right', label: 'Right Side' },
  { value: 'left', label: 'Left Side' },
  { value: 'bilateral', label: 'Bilateral (Both)' },
  { value: 'central', label: 'Central / Core' },
];

const STATUS_OPTIONS = [
  { value: 'active', label: 'Active' },
  { value: 'paused', label: 'Paused (Inactive)' },
  { value: 'completed', label: 'Completed' },
];

const INPUT_STYLE = {
  width: '100%',
  padding: '0.55rem 0.75rem',
  borderRadius: '6px',
  border: '1px solid var(--border-color, #cbd5e1)',
  background: 'var(--bg-main, #ffffff)',
  color: 'var(--text-main, #0f172a)',
  fontSize: '0.9rem',
};

const LABEL_STYLE = {
  display: 'block',
  marginBottom: '0.35rem',
  fontSize: '0.84rem',
  fontWeight: 500,
  color: 'var(--text-main, #0f172a)',
};

const PrescriptionModal = ({
  isOpen,
  onClose,
  patients = [],
  exercises = [],
  initialPatientId = null,
  initialPrescription = null,
  onPrescriptionCreated,
}) => {
  const isEditMode = Boolean(initialPrescription?.id);
  const filteredCatalog = exercises.filter((ex) =>
    typeof ex.is_active === 'boolean' ? ex.is_active : isExerciseActive(ex.slug || ex.id)
  );
  const selectableExercises =
    exercises.length > 0 ? filteredCatalog : DEFAULT_ACTIVE_EXERCISES;

  const [patientId, setPatientId] = useState(initialPatientId || '');
  const [exerciseId, setExerciseId] = useState('');
  const [affectedSide, setAffectedSide] = useState('right');
  const [sets, setSets] = useState(3);
  const [reps, setReps] = useState(10);
  const [frequency, setFrequency] = useState(5);
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [targetRom, setTargetRom] = useState('');
  const [status, setStatus] = useState('active');
  const [instructions, setInstructions] = useState('');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    if (!isOpen) return;

    const todayIso = new Date().toISOString().slice(0, 10);
    if (initialPrescription?.id) {
      setPatientId(initialPrescription.patient_id || initialPatientId || '');
      const initialSlug = initialPrescription.exercise_slug || initialPrescription.exercise_id;
      const defaultSlug = selectableExercises[0]?.slug || selectableExercises[0]?.id || '';
      const isInitialSelectable = selectableExercises.some(
        (ex) => (ex.slug || ex.id) === initialSlug
      );
      setExerciseId(isInitialSelectable || isExerciseActive(initialSlug) ? initialSlug : defaultSlug);
      setAffectedSide(initialPrescription.affected_side || 'right');
      setSets(initialPrescription.prescribed_sets ?? 3);
      setReps(initialPrescription.prescribed_reps ?? 10);
      setFrequency(initialPrescription.frequency_per_week ?? 5);
      setStartDate(
        initialPrescription.start_date ? String(initialPrescription.start_date).slice(0, 10) : todayIso
      );
      setEndDate(
        initialPrescription.end_date ? String(initialPrescription.end_date).slice(0, 10) : ''
      );
      setTargetRom(
        initialPrescription.target_rom_degrees != null
          ? String(initialPrescription.target_rom_degrees)
          : ''
      );
      setStatus(initialPrescription.status || 'active');
      setInstructions(initialPrescription.custom_instructions || '');
    } else {
      const targetId = initialPatientId || (patients.length > 0 ? patients[0].id : '');
      const matchedPatient = patients.find((p) => p.id === targetId || p.user_id === targetId);
      setPatientId(targetId);
      setExerciseId(selectableExercises[0]?.slug || selectableExercises[0]?.id || '');
      setAffectedSide(matchedPatient?.affected_side || 'right');
      setSets(3);
      setReps(10);
      setFrequency(5);
      setStartDate(todayIso);
      setEndDate('');
      setTargetRom('');
      setStatus('active');
      setInstructions('');
    }
    setError(null);
    setSuccess(false);
  }, [isOpen, initialPatientId, initialPrescription, patients, exercises]);

  if (!isOpen) return null;

  const handlePatientChange = (nextId) => {
    setPatientId(nextId);
    const matched = patients.find((p) => p.id === nextId || p.user_id === nextId);
    if (matched?.affected_side) {
      setAffectedSide(matched.affected_side);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);

    const parsedSets = Number(sets);
    const parsedReps = Number(reps);
    const parsedFreq = Number(frequency);

    if (!isEditMode && !patientId) {
      setError('Please select a patient from your roster.');
      return;
    }
    const isSelectedValid =
      selectableExercises.some((ex) => (ex.slug || ex.id) === exerciseId) ||
      isExerciseActive(exerciseId);
    if (!exerciseId || !isSelectedValid) {
      setError('Please select an active exercise from the catalog.');
      return;
    }
    if (Number.isNaN(parsedSets) || parsedSets < 1 || parsedSets > 20) {
      setError('Prescribed sets must be between 1 and 20.');
      return;
    }
    if (Number.isNaN(parsedReps) || parsedReps < 1 || parsedReps > 100) {
      setError('Prescribed repetitions must be between 1 and 100.');
      return;
    }
    if (Number.isNaN(parsedFreq) || parsedFreq < 1 || parsedFreq > 7) {
      setError('Weekly schedule frequency must be between 1 and 7 days.');
      return;
    }
    if (startDate && endDate && endDate < startDate) {
      setError('End date must be on or after the start date.');
      return;
    }

    setLoading(true);
    try {
      let res;
      if (isEditMode) {
        const updatePayload = {
          exercise_id: exerciseId,
          affected_side: affectedSide,
          prescribed_sets: parsedSets,
          prescribed_reps: parsedReps,
          frequency_per_week: parsedFreq,
          target_rom_degrees: targetRom !== '' ? Number(targetRom) : null,
          custom_instructions: instructions.trim() || '',
          start_date: startDate || null,
          end_date: endDate || null,
          status,
        };
        res = await updatePrescription(initialPrescription.id, updatePayload);
      } else {
        const createPayload = {
          patient_id: patientId,
          exercise_id: exerciseId,
          affected_side: affectedSide,
          prescribed_sets: parsedSets,
          prescribed_reps: parsedReps,
          frequency_per_week: parsedFreq,
          target_rom_degrees: targetRom !== '' ? Number(targetRom) : null,
          custom_instructions: instructions.trim() || null,
          start_date: startDate || null,
          end_date: endDate || null,
        };
        res = await createPrescription(createPayload);
      }

      setSuccess(true);
      if (onPrescriptionCreated) {
        onPrescriptionCreated(res, isEditMode ? 'updated' : 'created');
      }
      setTimeout(() => {
        onClose();
      }, 900);
    } catch (err) {
      setError(err?.message || 'Failed to save prescription. Please verify connection and try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      className="modal-overlay"
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        bottom: 0,
        backgroundColor: 'rgba(15, 23, 42, 0.75)',
        backdropFilter: 'blur(4px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
        padding: '1rem',
      }}
    >
      <div
        className="modal-container"
        style={{
          background: 'var(--bg-card, #ffffff)',
          borderRadius: 'var(--radius-lg, 12px)',
          border: '1px solid var(--border-color, #e2e8f0)',
          boxShadow: 'var(--shadow-xl, 0 20px 25px -5px rgba(0, 0, 0, 0.1))',
          width: '100%',
          maxWidth: '580px',
          maxHeight: '92vh',
          overflowY: 'auto',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '1.25rem 1.5rem',
            borderBottom: '1px solid var(--border-color, #e2e8f0)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <div
              style={{
                width: 36,
                height: 36,
                borderRadius: '8px',
                backgroundColor: 'rgba(13, 148, 136, 0.1)',
                color: 'var(--primary-color, #0d9488)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <DumbbellIcon size={20} />
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 600, color: 'var(--text-main, #0f172a)' }}>
                {isEditMode ? 'Edit Exercise Prescription' : 'Prescribe Exercise Routine'}
              </h3>
              <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--text-muted, #64748b)' }}>
                {isEditMode
                  ? 'Update protocol parameters, affected side, schedule, or status'
                  : 'Assign evidence-based protocol to an assigned patient'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            style={{
              background: 'none',
              border: 'none',
              cursor: 'pointer',
              color: 'var(--text-muted, #64748b)',
              padding: '0.25rem',
              display: 'flex',
            }}
          >
            <CloseIcon size={20} />
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ padding: '1.5rem', display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
          {error && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                padding: '0.75rem 1rem',
                borderRadius: '8px',
                backgroundColor: 'rgba(239, 68, 68, 0.1)',
                color: 'var(--danger-color, #ef4444)',
                fontSize: '0.875rem',
              }}
            >
              <AlertCircleIcon size={18} />
              <span>{error}</span>
            </div>
          )}

          {success && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                padding: '0.75rem 1rem',
                borderRadius: '8px',
                backgroundColor: 'rgba(16, 185, 129, 0.1)',
                color: '#059669',
                fontSize: '0.875rem',
              }}
            >
              <CheckCircleIcon size={18} />
              <span>{isEditMode ? 'Prescription updated!' : 'Prescription assigned successfully!'}</span>
            </div>
          )}

          <div className="form-group">
            <label style={LABEL_STYLE}>
              Target Patient <span style={{ color: 'var(--danger-color, #ef4444)' }}>*</span>
            </label>
            <select
              value={patientId}
              onChange={(e) => handlePatientChange(e.target.value)}
              disabled={isEditMode}
              style={{ ...INPUT_STYLE, opacity: isEditMode ? 0.75 : 1 }}
            >
              {patients.length === 0 ? (
                <option value="">No assigned patients in roster</option>
              ) : (
                patients.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} — {p.condition} ({p.stage})
                  </option>
                ))
              )}
            </select>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: '0.75rem' }}>
            <div className="form-group">
              <label style={LABEL_STYLE}>
                Exercise <span style={{ color: 'var(--danger-color, #ef4444)' }}>*</span>
              </label>
              <select
                value={exerciseId}
                onChange={(e) => setExerciseId(e.target.value)}
                style={INPUT_STYLE}
              >
                {selectableExercises.map((ex) => (
                  <option key={ex.slug || ex.id} value={ex.slug || ex.id}>
                    {ex.name} ({ex.target_joint || 'shoulder'})
                  </option>
                ))}
              </select>
            </div>

            <div className="form-group">
              <label style={LABEL_STYLE}>Affected Side</label>
              <select
                value={affectedSide}
                onChange={(e) => setAffectedSide(e.target.value)}
                style={INPUT_STYLE}
              >
                {SIDE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '0.75rem' }}>
            <div className="form-group">
              <label style={LABEL_STYLE}>Sets / Session</label>
              <input type="number" min="1" max="20" value={sets} onChange={(e) => setSets(e.target.value)} style={INPUT_STYLE} />
            </div>

            <div className="form-group">
              <label style={LABEL_STYLE}>Target Reps / Set</label>
              <input type="number" min="1" max="100" value={reps} onChange={(e) => setReps(e.target.value)} style={INPUT_STYLE} />
            </div>

            <div className="form-group">
              <label style={LABEL_STYLE}>Days / Week</label>
              <input
                type="number"
                min="1"
                max="7"
                value={frequency}
                onChange={(e) => setFrequency(e.target.value)}
                style={INPUT_STYLE}
              />
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: isEditMode ? '1fr 1fr 1fr' : '1fr 1fr 1fr', gap: '0.75rem' }}>
            <div className="form-group">
              <label style={LABEL_STYLE}>Start Date</label>
              <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} style={INPUT_STYLE} />
            </div>

            <div className="form-group">
              <label style={LABEL_STYLE}>End Date (Schedule)</label>
              <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} style={INPUT_STYLE} />
            </div>

            <div className="form-group">
              <label style={LABEL_STYLE}>Target ROM (°)</label>
              <input
                type="number"
                step="0.5"
                min="0"
                max="360"
                placeholder="e.g. 120"
                value={targetRom}
                onChange={(e) => setTargetRom(e.target.value)}
                style={INPUT_STYLE}
              />
            </div>
          </div>

          {isEditMode && (
            <div className="form-group">
              <label style={LABEL_STYLE}>Prescription Status</label>
              <select value={status} onChange={(e) => setStatus(e.target.value)} style={INPUT_STYLE}>
                {STATUS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="form-group">
            <label style={LABEL_STYLE}>
              Clinical Guidance Notes <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>(Visible to patient)</span>
            </label>
            <textarea
              rows="3"
              placeholder="e.g. Maintain smooth cadence, avoid lumbar hyperextension, stop immediately if pain exceeds 3/10."
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              style={{ ...INPUT_STYLE, fontSize: '0.875rem', resize: 'vertical' }}
            />
          </div>

          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'flex-end',
              gap: '0.75rem',
              marginTop: '0.25rem',
              paddingTop: '1rem',
              borderTop: '1px solid var(--border-color, #e2e8f0)',
            }}
          >
            <Button variant="outline" size="md" type="button" onClick={onClose} disabled={loading}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              type="submit"
              icon={DumbbellIcon}
              disabled={loading || success || (!isEditMode && patients.length === 0)}
            >
              {loading
                ? isEditMode
                  ? 'Saving Changes...'
                  : 'Assigning Routine...'
                : isEditMode
                ? 'Save Prescription'
                : 'Assign Routine'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default PrescriptionModal;

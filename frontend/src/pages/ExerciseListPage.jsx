import React, { useEffect, useState } from 'react';
import PageHeader from '../components/common/PageHeader';
import NavigationTabs from '../components/common/NavigationTabs';
import ExerciseCard from '../components/exercise/ExerciseCard';
import Sidebar from '../components/common/Sidebar';
import Button from '../components/common/Button';
import { getExercises, getMyPrescriptions } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { getExerciseDefinition, isExerciseActive, isSupportedExercise } from '../services/exerciseDefinitions';
import { isPatientRole, isValidRole } from '../utils/roles';

// Category tab definitions for currently active exercises
const CATEGORY_DEFS = [
  { id: 'all', label: 'All Exercises' },
  { id: 'shoulder', label: 'Shoulder & Neck' },
];

// Fallback catalog matching ONLY currently active exercises
export const FALLBACK_EXERCISES = [
  {
    id: 'shoulder-abduction-scapular',
    slug: 'shoulder-abduction-scapular',
    name: 'Shoulder Abduction (Scapular Plane)',
    title: 'Shoulder Abduction (Scapular Plane)',
    category: 'Shoulder & Neck',
    category_key: 'shoulder',
    difficulty: 'Gentle',
    default_reps: 12,
    default_sets: 3,
    targetReps: '12 Reps',
    targetSets: '3 Sets',
    targetJoint: 'shoulder',
    target_angle_max: 120.0,
    ai_configured: true,
    technique_tips: getExerciseDefinition('shoulder-abduction-scapular')?.techniqueTips || [],
    description: 'Raise arms in the scapular plane (30° forward) to avoid subacromial impingement.',
  },
  {
    id: 'shoulder-external-rotation',
    slug: 'shoulder-external-rotation',
    name: 'Shoulder External Rotation',
    title: 'Shoulder External Rotation',
    category: 'Shoulder & Neck',
    category_key: 'shoulder',
    difficulty: 'Moderate',
    default_reps: 15,
    default_sets: 3,
    targetReps: '15 Reps',
    targetSets: '3 Sets',
    targetJoint: 'shoulder',
    target_angle_max: 60.0,
    ai_configured: true,
    technique_tips: getExerciseDefinition('shoulder-external-rotation')?.techniqueTips || [],
    description: 'Key rotator cuff stability exercise using gentle resistance or active range.',
  },
];

/** Map a raw API exercise document to the shape ExerciseCard + session launcher expects */
export function mapApiExercise(ex) {
  const slug = ex.slug;
  const def = getExerciseDefinition(slug);
  const tips =
    Array.isArray(ex.technique_tips) && ex.technique_tips.length > 0
      ? ex.technique_tips
      : def?.techniqueTips || [];

  return {
    id: ex.id ?? slug,
    slug,
    name: ex.name,
    title: ex.name,
    category: ex.category,
    category_key: ex.category_key || ex.category?.toLowerCase().split(' ')[0] || '',
    difficulty: ex.difficulty ? ex.difficulty.charAt(0).toUpperCase() + ex.difficulty.slice(1) : 'Moderate',
    default_reps: ex.default_reps ?? 10,
    default_sets: ex.default_sets ?? 3,
    targetReps: `${ex.default_reps ?? 10} Reps`,
    targetSets: `${ex.default_sets ?? 3} Sets`,
    targetJoint: ex.target_joint,
    target_angle_max: ex.target_angle_max ?? null,
    target_hold_seconds: ex.target_hold_seconds ?? null,
    ai_configured:
      typeof ex.ai_configured === 'boolean' ? ex.ai_configured : isSupportedExercise(slug),
    ai_status: ex.ai_status || (isSupportedExercise(slug) ? 'ready' : 'requires_ai_configuration'),
    is_active: ex.is_active !== false,
    safety_precautions: Array.isArray(ex.safety_precautions) ? ex.safety_precautions : [],
    supported_sides: Array.isArray(ex.supported_sides) ? ex.supported_sides : ['left', 'right'],
    technique_tips: tips,
    description: ex.description,
  };
}

/** Build structured session navigation payload from a catalog exercise card. */
export function buildSessionPayloadFromExercise(exercise) {
  if (!exercise) return null;
  return {
    exercise_id: exercise.id || exercise.slug,
    exercise_slug: exercise.slug,
    exercise_name: exercise.name || exercise.title,
    prescribed_reps: Number(exercise.default_reps) || 10,
    prescribed_sets: Number(exercise.default_sets) || 3,
    target_rom_degrees: exercise.target_angle_max ?? null,
    target_hold_seconds: exercise.target_hold_seconds ?? null,
    target_joint: exercise.targetJoint || null,
    technique_tips: Array.isArray(exercise.technique_tips) ? exercise.technique_tips : [],
    description: exercise.description || null,
    is_prescribed: false,
  };
}

const ExerciseListPage = ({ onNavigate }) => {
  const { user, isAuthenticated, verifyingAuth } = useAuth();
  const hasVerifiedSession = Boolean(isAuthenticated && isValidRole(user?.role));
  const canStartSession = hasVerifiedSession && isPatientRole(user?.role);

  const [activeCategory, setActiveCategory] = useState('all');
  const [exercises, setExercises] = useState(FALLBACK_EXERCISES);
  const [prescribedSlugs, setPrescribedSlugs] = useState({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [dataSource, setDataSource] = useState('fallback'); // 'api' | 'fallback'

  // Fetch active exercises (and active prescriptions for patients) after server-verified auth
  useEffect(() => {
    if (!hasVerifiedSession) {
      setLoading(false);
      return undefined;
    }

    let cancelled = false;
    setLoading(true);
    setLoadError(null);

    const requests = [getExercises()];
    if (canStartSession) {
      requests.push(getMyPrescriptions().catch(() => ({ assignments: [] })));
    }

    Promise.all(requests)
      .then(([data, rxRes]) => {
        if (cancelled) return;
        if (Array.isArray(data?.exercises)) {
          const activeList = data.exercises
            .filter(
              (ex) =>
                (typeof ex.is_active === 'boolean' ? ex.is_active : isExerciseActive(ex.slug)) &&
                isSupportedExercise(ex.slug)
            )
            .map(mapApiExercise);
          setExercises(activeList);
          setDataSource('api');
        } else {
          setDataSource('fallback');
        }
        if (Array.isArray(rxRes?.assignments)) {
          const map = {};
          for (const a of rxRes.assignments) {
            if (a?.exercise_slug && !map[a.exercise_slug]) {
              map[a.exercise_slug] = a;
            }
          }
          setPrescribedSlugs(map);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setLoadError(err?.message || 'Unable to reach live exercise catalog. Showing offline active catalog.');
          setDataSource('fallback');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [hasVerifiedSession, canStartSession]);

  if (verifyingAuth) {
    return null;
  }

  if (!hasVerifiedSession) {
    return (
      <div className="dashboard-layout">
        <main className="dashboard-content">
          <div className="card" style={{ maxWidth: 520, margin: '40px auto', textAlign: 'center', padding: 32 }}>
            <h3 style={{ marginTop: 0 }}>Authentication Required</h3>
            <p style={{ color: 'var(--text-muted)', marginBottom: 20 }}>
              Please select your role and sign in before browsing active rehabilitation exercises.
            </p>
            <Button variant="primary" onClick={() => onNavigate('role-select', { reason: 'exercises' })}>
              Select Role &amp; Sign In
            </Button>
          </div>
        </main>
      </div>
    );
  }

  // Build category tabs dynamically with live counts (preserving Shoulder & Neck default)
  const dynamicCategories = [...CATEGORY_DEFS];
  exercises.forEach((ex) => {
    if (ex.category_key && !dynamicCategories.some((c) => c.id === ex.category_key)) {
      dynamicCategories.push({ id: ex.category_key, label: ex.category || ex.category_key });
    }
  });
  const categories = dynamicCategories.map((cat) => ({
    ...cat,
    count:
      cat.id === 'all'
        ? exercises.length
        : exercises.filter((ex) => ex.category_key === cat.id).length,
  }));

  const filteredExercises =
    activeCategory === 'all'
      ? exercises
      : exercises.filter((ex) => ex.category_key === activeCategory);

  const handleStartExercise = (exercise) => {
    const matchedRx = prescribedSlugs[exercise.slug];
    if (matchedRx) {
      onNavigate('session', { ...matchedRx, is_prescribed: true });
      return;
    }
    const payload = buildSessionPayloadFromExercise(exercise);
    onNavigate('session', payload);
  };

  return (
    <div className="dashboard-layout">
      <Sidebar activePage="exercises" onNavigate={onNavigate} />

      <main className="dashboard-content">
        <PageHeader
          badge="Catalog & Protocols"
          title="Rehabilitation Exercise Library"
          description={
            dataSource === 'api'
              ? 'Exercise catalog loaded live from the database. AI real-time angle analysis enabled.'
              : 'Browse prescribed exercises with built-in AI real-time angle analysis and posture feedback.'
          }
        />

        <NavigationTabs
          tabs={categories}
          activeTab={activeCategory}
          onTabChange={setActiveCategory}
        />

        {loadError && (
          <div
            role="status"
            style={{
              marginBottom: 14,
              padding: '10px 14px',
              borderRadius: 'var(--radius-md)',
              background: '#fffbeb',
              border: '1px solid #fde68a',
              color: '#92400e',
              fontSize: '0.84rem',
              fontWeight: 600,
            }}
          >
            {loadError}
          </div>
        )}

        {loading ? (
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 8 }}>
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                style={{
                  flex: '1 1 280px',
                  height: 220,
                  borderRadius: 'var(--radius-lg)',
                  background: 'linear-gradient(90deg, var(--bg-subtle) 25%, var(--border-subtle) 50%, var(--bg-subtle) 75%)',
                  backgroundSize: '200% 100%',
                  animation: 'shimmer 1.4s infinite',
                }}
              />
            ))}
          </div>
        ) : (
          <div className="exercise-grid">
            {filteredExercises.map((exercise) => {
              const rx = prescribedSlugs[exercise.slug];
              return (
                <ExerciseCard
                  key={exercise.id}
                  title={exercise.title}
                  category={rx ? `${exercise.category} • Prescribed` : exercise.category}
                  difficulty={exercise.difficulty}
                  targetReps={rx ? `${rx.prescribed_reps} Reps` : exercise.targetReps}
                  targetSets={rx ? `${rx.prescribed_sets} Sets` : exercise.targetSets}
                  targetJoint={exercise.targetJoint}
                  description={rx?.custom_instructions || exercise.description}
                  aiConfigured={exercise.ai_configured !== false && isSupportedExercise(exercise.slug)}
                  onStart={canStartSession ? () => handleStartExercise(exercise) : undefined}
                />
              );
            })}
            {filteredExercises.length === 0 && (
              <p style={{ color: 'var(--text-muted)', padding: '32px 0' }}>
                No exercises in this category yet.
              </p>
            )}
          </div>
        )}
      </main>
    </div>
  );
};

export default ExerciseListPage;

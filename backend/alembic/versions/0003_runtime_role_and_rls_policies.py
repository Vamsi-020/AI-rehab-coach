"""runtime_role_and_rls_policies

Revision ID: 0003_runtime_rls_policies
Revises: 0002_enable_rls
Create Date: 2026-12-20 16:35:00.000000

Creates least-privilege runtime database role ``rehab_app_user`` (NOBYPASSRLS),
private RLS & pre-auth helper functions in ``app_private``, explicit table grants
(excluding ``alembic_version``), and per-table Row Level Security policies across
all 14 application tables.

NOTE: Runs on PostgreSQL only (safe no-op on SQLite test engines).
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_runtime_rls_policies"
down_revision: Union[str, Sequence[str], None] = "0002_enable_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_APP_TABLES = [
    "users",
    "patients",
    "therapists",
    "exercises",
    "exercise_assignments",
    "rehabilitation_sessions",
    "progress_records",
    "notifications",
    "notification_preferences",
    "appointments",
    "invoices",
    "invoice_line_items",
    "payments",
    "clinic_settings",
]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # 1. Create dedicated non-BYPASSRLS runtime role (NOLOGIN by default; operator sets password cleanly)
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rehab_app_user') THEN
                CREATE ROLE rehab_app_user WITH
                    NOLOGIN
                    NOSUPERUSER
                    NOCREATEDB
                    NOCREATEROLE
                    NOINHERIT
                    NOBYPASSRLS;
            ELSE
                ALTER ROLE rehab_app_user WITH
                    NOSUPERUSER
                    NOCREATEDB
                    NOCREATEROLE
                    NOINHERIT
                    NOBYPASSRLS;
            END IF;
        END $$;
        """
    )

    # 2. Private schema & transaction-local RLS / narrowed auth helpers
    op.execute("CREATE SCHEMA IF NOT EXISTS app_private")
    op.execute("REVOKE ALL ON SCHEMA app_private FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            REVOKE ALL ON SCHEMA app_private FROM anon, authenticated;
        EXCEPTION WHEN undefined_object THEN
            NULL;
        END $$;
        """
    )
    op.execute("GRANT USAGE ON SCHEMA app_private TO rehab_app_user")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.current_user_id()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT CASE
                WHEN NULLIF(current_setting('app.user_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                THEN NULLIF(current_setting('app.user_id', true), '')::uuid
                ELSE NULL
            END;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.current_user_role()
        RETURNS text
        LANGUAGE sql
        STABLE
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT LOWER(COALESCE(NULLIF(current_setting('app.user_role', true), ''), ''));
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.is_admin()
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT app_private.current_user_role() = 'admin'
               AND app_private.current_user_id() IS NOT NULL;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.is_clinician()
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT app_private.current_user_role() IN ('physiotherapist', 'therapist')
               AND app_private.current_user_id() IS NOT NULL;
        $$;
        """
    )

    # SECURITY DEFINER relationship predicates avoid recursive policy evaluation across tables
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.is_assigned_patient(target_patient_uid uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.patients p
                WHERE p.user_id = target_patient_uid
                  AND p.assigned_therapist_user_id = app_private.current_user_id()
            );
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.is_patient_therapist(target_therapist_uid uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.patients p
                WHERE p.user_id = app_private.current_user_id()
                  AND p.assigned_therapist_user_id = target_therapist_uid
            )
            OR EXISTS (
                SELECT 1
                FROM public.exercise_assignments ea
                WHERE ea.patient_user_id = app_private.current_user_id()
                  AND ea.therapist_user_id = target_therapist_uid
            );
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.is_own_assignment(target_assignment_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.exercise_assignments ea
                WHERE ea.id = target_assignment_id
                  AND ea.patient_user_id = app_private.current_user_id()
            );
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.is_patient_assigned_exercise(target_exercise_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.exercise_assignments ea
                WHERE ea.patient_user_id = app_private.current_user_id()
                  AND ea.exercise_id = target_exercise_id
            );
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.is_invoice_accessible(target_invoice_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.invoices inv
                WHERE inv.id = target_invoice_id
                  AND (
                      app_private.is_admin()
                      OR inv.patient_user_id = app_private.current_user_id()
                      OR (app_private.is_clinician() AND app_private.is_assigned_patient(inv.patient_user_id))
                  )
            );
        $$;
        """
    )

    # Narrow pre-auth functions returning strictly minimum fields
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.get_login_challenge(p_email text)
        RETURNS TABLE(
            id uuid,
            email varchar,
            full_name varchar,
            name varchar,
            role varchar,
            status varchar,
            is_active boolean,
            hashed_password varchar,
            created_at timestamptz,
            updated_at timestamptz
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT u.id, u.email, u.full_name, u.name, u.role, u.status, u.is_active,
                   u.hashed_password, u.created_at, u.updated_at
            FROM public.users u
            WHERE LOWER(u.email) = LOWER(TRIM(p_email))
               OR u.email = TRIM(p_email)
            LIMIT 1;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.get_jwt_user_profile(p_id uuid, p_legacy_id text)
        RETURNS TABLE(
            id uuid,
            email varchar,
            full_name varchar,
            name varchar,
            role varchar,
            status varchar,
            is_active boolean,
            avatar_url varchar,
            password_changed_at timestamptz,
            created_at timestamptz,
            updated_at timestamptz
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT u.id, u.email, u.full_name, u.name, u.role, u.status, u.is_active,
                   u.avatar_url, u.password_changed_at, u.created_at, u.updated_at
            FROM public.users u
            WHERE (p_id IS NOT NULL AND u.id = p_id)
               OR (p_legacy_id IS NOT NULL AND u.legacy_mongo_id = LOWER(TRIM(p_legacy_id)))
            LIMIT 1;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.register_patient_account(
            p_id uuid,
            p_email text,
            p_full_name text,
            p_hashed_password text
        )
        RETURNS TABLE(
            id uuid,
            email varchar,
            full_name varchar,
            name varchar,
            role varchar,
            status varchar,
            is_active boolean,
            created_at timestamptz,
            updated_at timestamptz
        )
        LANGUAGE plpgsql
        VOLATILE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        #variable_conflict use_column
        DECLARE
            v_email text := LOWER(TRIM(COALESCE(p_email, '')));
            v_name text := TRIM(COALESCE(p_full_name, ''));
            v_hash text := COALESCE(p_hashed_password, '');
            v_now timestamptz := NOW();
        BEGIN
            IF LENGTH(v_email) < 3 OR POSITION('@' IN v_email) = 0 OR LENGTH(v_name) < 2 THEN
                RAISE EXCEPTION 'Invalid email or full_name for registration' USING ERRCODE = '22023';
            END IF;
            IF LEFT(v_hash, 3) NOT IN ('$2a', '$2b', '$2y') THEN
                RAISE EXCEPTION 'Invalid password hash format' USING ERRCODE = '22023';
            END IF;
            IF EXISTS (
                SELECT 1 FROM public.users u
                WHERE LOWER(u.email) = v_email OR u.email = TRIM(p_email)
            ) THEN
                RAISE EXCEPTION 'Account email already exists' USING ERRCODE = '23505';
            END IF;

            RETURN QUERY
            INSERT INTO public.users (
                id, email, full_name, name, hashed_password,
                role, status, is_active, avatar_url, created_at, updated_at
            )
            VALUES (
                p_id, v_email, v_name, v_name, p_hashed_password,
                'patient', 'active', true, NULL, v_now, v_now
            )
            RETURNING
                public.users.id, public.users.email, public.users.full_name, public.users.name,
                public.users.role, public.users.status, public.users.is_active,
                public.users.created_at, public.users.updated_at;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.create_notification_scoped(
            p_id uuid,
            p_recipient_user_id uuid,
            p_type varchar,
            p_category varchar,
            p_title varchar,
            p_message text,
            p_action_url varchar,
            p_event_key varchar,
            p_respect_preferences boolean
        )
        RETURNS TABLE(
            id uuid,
            recipient_user_id uuid,
            type varchar,
            category varchar,
            title varchar,
            message text,
            action_url varchar,
            is_read boolean,
            read_at timestamptz,
            event_key varchar,
            created_at timestamptz,
            updated_at timestamptz
        )
        LANGUAGE plpgsql
        VOLATILE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        #variable_conflict use_column
        DECLARE
            v_allowed boolean := false;
            v_enabled boolean := true;
            v_now timestamptz := NOW();
        BEGIN
            v_allowed := (
                app_private.is_admin()
                OR p_recipient_user_id = app_private.current_user_id()
                OR (app_private.is_clinician() AND app_private.is_assigned_patient(p_recipient_user_id))
                OR (app_private.current_user_role() = 'patient' AND app_private.is_patient_therapist(p_recipient_user_id))
            );
            IF NOT v_allowed THEN
                RAISE EXCEPTION 'Insufficient privileges to emit notification for recipient' USING ERRCODE = '42501';
            END IF;

            IF p_respect_preferences AND p_category IN ('appointments', 'billing', 'rehabilitation', 'progress') THEN
                SELECT CASE p_category
                    WHEN 'appointments' THEN np.appointments
                    WHEN 'billing' THEN np.billing
                    WHEN 'rehabilitation' THEN np.rehabilitation
                    WHEN 'progress' THEN np.progress
                    ELSE true
                END INTO v_enabled
                FROM public.notification_preferences np
                WHERE np.user_id = p_recipient_user_id
                LIMIT 1;
                IF COALESCE(v_enabled, true) = false THEN
                    RETURN;
                END IF;
            END IF;

            IF p_event_key IS NOT NULL THEN
                RETURN QUERY
                SELECT n.id, n.recipient_user_id, n.type, n.category, n.title, n.message,
                       n.action_url, n.is_read, n.read_at, n.event_key, n.created_at, n.updated_at
                FROM public.notifications n
                WHERE n.recipient_user_id = p_recipient_user_id
                  AND n.event_key = p_event_key
                LIMIT 1;
                IF FOUND THEN
                    RETURN;
                END IF;
            END IF;

            RETURN QUERY
            INSERT INTO public.notifications (
                id, recipient_user_id, type, category, title, message,
                action_url, is_read, read_at, event_key, created_at, updated_at
            )
            VALUES (
                p_id, p_recipient_user_id, p_type, p_category, p_title, p_message,
                p_action_url, false, NULL, p_event_key, v_now, v_now
            )
            ON CONFLICT (recipient_user_id, event_key) WHERE event_key IS NOT NULL DO NOTHING
            RETURNING
                public.notifications.id, public.notifications.recipient_user_id, public.notifications.type,
                public.notifications.category, public.notifications.title, public.notifications.message,
                public.notifications.action_url, public.notifications.is_read, public.notifications.read_at,
                public.notifications.event_key, public.notifications.created_at, public.notifications.updated_at;

            IF NOT FOUND AND p_event_key IS NOT NULL THEN
                RETURN QUERY
                SELECT n.id, n.recipient_user_id, n.type, n.category, n.title, n.message,
                       n.action_url, n.is_read, n.read_at, n.event_key, n.created_at, n.updated_at
                FROM public.notifications n
                WHERE n.recipient_user_id = p_recipient_user_id
                  AND n.event_key = p_event_key
                LIMIT 1;
            END IF;
        END;
        $$;
        """
    )

    # Lock down EXECUTE permissions strictly to rehab_app_user
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app_private FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app_private FROM anon, authenticated;
        EXCEPTION WHEN undefined_object THEN
            NULL;
        END $$;
        """
    )
    op.execute("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app_private TO rehab_app_user")

    # 3. Least-privilege table, sequence & schema grants (excluding alembic_version)
    op.execute("GRANT USAGE ON SCHEMA public TO rehab_app_user")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rehab_app_user")
    op.execute('REVOKE ALL ON TABLE public."alembic_version" FROM PUBLIC, rehab_app_user')
    for tbl in _APP_TABLES:
        op.execute(f'ALTER TABLE public."{tbl}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."{tbl}" TO rehab_app_user')

    # 4. Explicit RLS Policies across all 14 application tables

    # (1) users
    op.execute(
        """
        CREATE POLICY users_select_policy ON public.users
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(id))
            OR app_private.is_patient_therapist(id)
        );
        CREATE POLICY users_insert_policy ON public.users
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY users_update_policy ON public.users
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY users_delete_policy ON public.users
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (2) patients
    op.execute(
        """
        CREATE POLICY patients_select_policy ON public.patients
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND assigned_therapist_user_id = app_private.current_user_id())
        );
        CREATE POLICY patients_insert_policy ON public.patients
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY patients_update_policy ON public.patients
        FOR UPDATE TO rehab_app_user
        USING (
            app_private.is_admin()
            OR (app_private.is_clinician() AND assigned_therapist_user_id = app_private.current_user_id())
        )
        WITH CHECK (
            app_private.is_admin()
            OR (app_private.is_clinician() AND assigned_therapist_user_id = app_private.current_user_id())
        );
        CREATE POLICY patients_delete_policy ON public.patients
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (3) therapists
    op.execute(
        """
        CREATE POLICY therapists_select_policy ON public.therapists
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR user_id = app_private.current_user_id()
            OR app_private.is_patient_therapist(user_id)
        );
        CREATE POLICY therapists_insert_policy ON public.therapists
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY therapists_update_policy ON public.therapists
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY therapists_delete_policy ON public.therapists
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (4) exercises (public reads restricted to active exercises; assigned/clinician/admin visibility preserved)
    op.execute(
        """
        CREATE POLICY exercises_select_policy ON public.exercises
        FOR SELECT TO rehab_app_user
        USING (
            is_active = true
            OR app_private.is_admin()
            OR app_private.is_clinician()
            OR app_private.is_patient_assigned_exercise(id)
        );
        CREATE POLICY exercises_insert_policy ON public.exercises
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY exercises_update_policy ON public.exercises
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY exercises_delete_policy ON public.exercises
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (5) exercise_assignments
    op.execute(
        """
        CREATE POLICY assignments_select_policy ON public.exercise_assignments
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY assignments_insert_policy ON public.exercise_assignments
        FOR INSERT TO rehab_app_user
        WITH CHECK (
            app_private.is_admin()
            OR (
                app_private.is_clinician()
                AND therapist_user_id = app_private.current_user_id()
                AND app_private.is_assigned_patient(patient_user_id)
            )
        );
        CREATE POLICY assignments_update_policy ON public.exercise_assignments
        FOR UPDATE TO rehab_app_user
        USING (
            app_private.is_admin()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        )
        WITH CHECK (
            app_private.is_admin()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY assignments_delete_policy ON public.exercise_assignments
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (6) rehabilitation_sessions
    op.execute(
        """
        CREATE POLICY sessions_select_policy ON public.rehabilitation_sessions
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY sessions_insert_policy ON public.rehabilitation_sessions
        FOR INSERT TO rehab_app_user
        WITH CHECK (
            app_private.is_admin()
            OR (
                app_private.current_user_role() = 'patient'
                AND patient_user_id = app_private.current_user_id()
                AND (assignment_id IS NULL OR app_private.is_own_assignment(assignment_id))
            )
        );
        CREATE POLICY sessions_update_policy ON public.rehabilitation_sessions
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY sessions_delete_policy ON public.rehabilitation_sessions
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (7) progress_records
    op.execute(
        """
        CREATE POLICY progress_select_policy ON public.progress_records
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY progress_insert_policy ON public.progress_records
        FOR INSERT TO rehab_app_user
        WITH CHECK (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY progress_update_policy ON public.progress_records
        FOR UPDATE TO rehab_app_user
        USING (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        )
        WITH CHECK (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY progress_delete_policy ON public.progress_records
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (8) notifications
    op.execute(
        """
        CREATE POLICY notifications_select_policy ON public.notifications
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR recipient_user_id = app_private.current_user_id()
        );
        CREATE POLICY notifications_insert_policy ON public.notifications
        FOR INSERT TO rehab_app_user
        WITH CHECK (
            app_private.is_admin()
            OR recipient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(recipient_user_id))
            OR (app_private.current_user_role() = 'patient' AND app_private.is_patient_therapist(recipient_user_id))
        );
        CREATE POLICY notifications_update_policy ON public.notifications
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin() OR recipient_user_id = app_private.current_user_id())
        WITH CHECK (app_private.is_admin() OR recipient_user_id = app_private.current_user_id());
        CREATE POLICY notifications_delete_policy ON public.notifications
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (9) notification_preferences
    op.execute(
        """
        CREATE POLICY notif_prefs_select_policy ON public.notification_preferences
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(user_id))
            OR (app_private.current_user_role() = 'patient' AND app_private.is_patient_therapist(user_id))
        );
        CREATE POLICY notif_prefs_insert_policy ON public.notification_preferences
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin() OR user_id = app_private.current_user_id());
        CREATE POLICY notif_prefs_update_policy ON public.notification_preferences
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin() OR user_id = app_private.current_user_id())
        WITH CHECK (app_private.is_admin() OR user_id = app_private.current_user_id());
        CREATE POLICY notif_prefs_delete_policy ON public.notification_preferences
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (10) appointments
    op.execute(
        """
        CREATE POLICY appointments_select_policy ON public.appointments
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND therapist_user_id = app_private.current_user_id())
        );
        CREATE POLICY appointments_insert_policy ON public.appointments
        FOR INSERT TO rehab_app_user
        WITH CHECK (
            app_private.is_admin()
            OR (
                app_private.is_clinician()
                AND therapist_user_id = app_private.current_user_id()
                AND app_private.is_assigned_patient(patient_user_id)
            )
        );
        CREATE POLICY appointments_update_policy ON public.appointments
        FOR UPDATE TO rehab_app_user
        USING (
            app_private.is_admin()
            OR (
                app_private.is_clinician()
                AND therapist_user_id = app_private.current_user_id()
                AND app_private.is_assigned_patient(patient_user_id)
            )
        )
        WITH CHECK (
            app_private.is_admin()
            OR (
                app_private.is_clinician()
                AND therapist_user_id = app_private.current_user_id()
                AND app_private.is_assigned_patient(patient_user_id)
            )
        );
        CREATE POLICY appointments_delete_policy ON public.appointments
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (11) invoices
    op.execute(
        """
        CREATE POLICY invoices_select_policy ON public.invoices
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY invoices_insert_policy ON public.invoices
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY invoices_update_policy ON public.invoices
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY invoices_delete_policy ON public.invoices
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (12) invoice_line_items
    op.execute(
        """
        CREATE POLICY invoice_items_select_policy ON public.invoice_line_items
        FOR SELECT TO rehab_app_user
        USING (app_private.is_invoice_accessible(invoice_id));
        CREATE POLICY invoice_items_insert_policy ON public.invoice_line_items
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY invoice_items_update_policy ON public.invoice_line_items
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY invoice_items_delete_policy ON public.invoice_line_items
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (13) payments
    op.execute(
        """
        CREATE POLICY payments_select_policy ON public.payments
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR patient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(patient_user_id))
        );
        CREATE POLICY payments_insert_policy ON public.payments
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY payments_update_policy ON public.payments
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY payments_delete_policy ON public.payments
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )

    # (14) clinic_settings
    op.execute(
        """
        CREATE POLICY clinic_settings_select_policy ON public.clinic_settings
        FOR SELECT TO rehab_app_user
        USING (true);
        CREATE POLICY clinic_settings_insert_policy ON public.clinic_settings
        FOR INSERT TO rehab_app_user
        WITH CHECK (app_private.is_admin());
        CREATE POLICY clinic_settings_update_policy ON public.clinic_settings
        FOR UPDATE TO rehab_app_user
        USING (app_private.is_admin())
        WITH CHECK (app_private.is_admin());
        CREATE POLICY clinic_settings_delete_policy ON public.clinic_settings
        FOR DELETE TO rehab_app_user
        USING (app_private.is_admin());
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for tbl in _APP_TABLES:
        op.execute(
            f"""
            DO $$
            DECLARE r RECORD;
            BEGIN
                FOR r IN SELECT policyname FROM pg_policies WHERE schemaname = 'public' AND tablename = '{tbl}'
                LOOP
                    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', r.policyname, '{tbl}');
                END LOOP;
            END $$;
            """
        )
        op.execute(f'REVOKE ALL ON TABLE public."{tbl}" FROM rehab_app_user')

    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM rehab_app_user")
    op.execute("REVOKE USAGE ON SCHEMA public FROM rehab_app_user")
    op.execute("DROP SCHEMA IF EXISTS app_private CASCADE")

"""patient_approval_workflow

Revision ID: 0005_patient_approval_workflow
Revises: 0004_notif_scoped_auth
Create Date: 2026-12-22 17:35:00.000000

Stage 1 database foundation for Patient Registration & Approval workflow:
- Extends users.status check constraint to allow 'rejected' alongside 'pending', 'active', 'inactive'.
- Adds approval audit fields on users (approval_reviewed_by_user_id, approval_reviewed_at, approval_rejection_reason).
- Adds therapists.referral_code and patients.requested_therapist_user_id / clinic_organization for scoped review.
- Preserves existing active patient records and RLS protections while adding scoped PostgreSQL
  SECURITY DEFINER functions and RLS visibility rules for clinician/admin registration review.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0005_patient_approval_workflow"
down_revision: Union[str, Sequence[str], None] = "0004_notif_scoped_auth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Extend users table: 'rejected' status + reviewer audit metadata
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint(op.f("ck_users_valid_user_status"), type_="check")
        batch_op.add_column(sa.Column("approval_reviewed_by_user_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("approval_reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("approval_rejection_reason", sa.String(length=400), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_users_approval_reviewed_by_user_id_users"),
            "users",
            ["approval_reviewed_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_check_constraint(
            op.f("ck_users_valid_user_status"),
            "status IN ('active', 'inactive', 'pending', 'rejected')",
        )
        batch_op.create_index("ix_users_status", ["status"], unique=False)

    # 2. Extend patients table: requested clinician & clinic scope columns
    with op.batch_alter_table("patients") as batch_op:
        batch_op.add_column(sa.Column("requested_therapist_user_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("clinic_organization", sa.String(length=255), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_patients_requested_therapist_user_id_users"),
            "users",
            ["requested_therapist_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_patients_requested_therapist_user_id",
            ["requested_therapist_user_id"],
            unique=False,
        )

    # 3. Extend therapists table: unique clinic referral code
    with op.batch_alter_table("therapists") as batch_op:
        batch_op.add_column(sa.Column("referral_code", sa.String(length=32), nullable=True))
        batch_op.create_unique_constraint(op.f("uq_therapists_referral_code"), ["referral_code"])

    if bind.dialect.name != "postgresql":
        return

    # 4. PostgreSQL app_private SECURITY DEFINER helpers & RLS policy enhancements
    op.execute("DROP FUNCTION IF EXISTS app_private.get_login_challenge(text)")
    op.execute(
        """
        CREATE FUNCTION app_private.get_login_challenge(p_email text)
        RETURNS TABLE(
            id uuid,
            email varchar,
            full_name varchar,
            name varchar,
            role varchar,
            status varchar,
            is_active boolean,
            hashed_password varchar,
            approval_rejection_reason varchar,
            created_at timestamptz,
            updated_at timestamptz
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT u.id, u.email, u.full_name, u.name, u.role, u.status, u.is_active,
                   u.hashed_password, u.approval_rejection_reason, u.created_at, u.updated_at
            FROM public.users u
            WHERE LOWER(u.email) = LOWER(TRIM(p_email))
               OR u.email = TRIM(p_email)
            LIMIT 1;
        $$;
        """
    )

    op.execute("DROP FUNCTION IF EXISTS app_private.get_jwt_user_profile(uuid, text)")
    op.execute(
        """
        CREATE FUNCTION app_private.get_jwt_user_profile(p_id uuid, p_legacy_id text)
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
            approval_rejection_reason varchar,
            created_at timestamptz,
            updated_at timestamptz
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT u.id, u.email, u.full_name, u.name, u.role, u.status, u.is_active,
                   u.avatar_url, u.password_changed_at, u.approval_rejection_reason,
                   u.created_at, u.updated_at
            FROM public.users u
            WHERE (p_id IS NOT NULL AND u.id = p_id)
               OR (p_legacy_id IS NOT NULL AND u.legacy_mongo_id = LOWER(TRIM(p_legacy_id)))
            LIMIT 1;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.register_patient_for_approval(
            p_id uuid,
            p_email text,
            p_full_name text,
            p_hashed_password text,
            p_injury_condition text DEFAULT NULL,
            p_referral_code text DEFAULT NULL
        )
        RETURNS TABLE(
            id uuid,
            email varchar,
            full_name varchar,
            name varchar,
            role varchar,
            status varchar,
            is_active boolean,
            requested_therapist_user_id uuid,
            clinic_organization varchar,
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
            v_ref_code text := NULLIF(UPPER(TRIM(COALESCE(p_referral_code, ''))), '');
            v_condition text := COALESCE(NULLIF(TRIM(COALESCE(p_injury_condition, '')), ''), 'General Physical Rehabilitation');
            v_req_therapist_uid uuid := NULL;
            v_clinic_org varchar(255) := NULL;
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

            IF v_ref_code IS NOT NULL THEN
                SELECT t.user_id, t.clinic_organization
                INTO v_req_therapist_uid, v_clinic_org
                FROM public.therapists t
                JOIN public.users u ON u.id = t.user_id
                WHERE UPPER(TRIM(t.referral_code)) = v_ref_code
                  AND u.is_active = true
                  AND u.status = 'active'
                  AND u.role IN ('physiotherapist', 'therapist')
                  AND t.is_accepting_patients = true
                LIMIT 1;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Invalid registration or referral details' USING ERRCODE = '22023';
                END IF;
            END IF;

            INSERT INTO public.users (
                id, email, full_name, name, hashed_password,
                role, status, is_active, avatar_url, created_at, updated_at
            )
            VALUES (
                p_id, v_email, v_name, v_name, p_hashed_password,
                'patient', 'pending', false, NULL, v_now, v_now
            );

            INSERT INTO public.patients (
                id, user_id, assigned_therapist_user_id, requested_therapist_user_id,
                clinic_organization, injury_condition, affected_side, protocol_stage,
                baseline_rom_degrees, target_rom_degrees, medical_notes, created_at, updated_at
            )
            VALUES (
                gen_random_uuid(), p_id, NULL, v_req_therapist_uid,
                v_clinic_org, LEFT(v_condition, 255), 'right', 'Pending Review',
                90.0, 135.0, NULL, v_now, v_now
            );

            RETURN QUERY
            SELECT u.id, u.email, u.full_name, u.name, u.role, u.status, u.is_active,
                   v_req_therapist_uid, v_clinic_org, u.created_at, u.updated_at
            FROM public.users u
            WHERE u.id = p_id
            LIMIT 1;
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.can_clinician_review_patient(p_patient_user_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT COALESCE(
                app_private.current_user_id() IS NOT NULL
                AND p_patient_user_id IS NOT NULL
                AND app_private.is_clinician() IS TRUE
                AND EXISTS (
                    SELECT 1
                    FROM public.users pu
                    JOIN public.patients p ON p.user_id = pu.id
                    JOIN public.therapists ct ON ct.user_id = app_private.current_user_id()
                    JOIN public.users cu ON cu.id = ct.user_id
                    WHERE pu.id = p_patient_user_id
                      AND pu.role = 'patient'
                      AND cu.is_active = true
                      AND cu.status = 'active'
                      AND (
                          p.assigned_therapist_user_id = app_private.current_user_id()
                          OR (
                              p.assigned_therapist_user_id IS NULL
                              AND p.requested_therapist_user_id = app_private.current_user_id()
                              AND (
                                  p.clinic_organization IS NULL
                                  OR p.clinic_organization = ct.clinic_organization
                              )
                          )
                      )
                ),
                false
            );
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_private.review_patient_registration(
            p_patient_user_id uuid,
            p_decision text,
            p_reason text DEFAULT NULL
        )
        RETURNS TABLE(
            id uuid,
            email varchar,
            full_name varchar,
            name varchar,
            role varchar,
            status varchar,
            is_active boolean,
            approval_reviewed_by_user_id uuid,
            approval_reviewed_at timestamptz,
            approval_rejection_reason varchar,
            assigned_therapist_user_id uuid,
            updated_at timestamptz
        )
        LANGUAGE plpgsql
        VOLATILE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        #variable_conflict use_column
        DECLARE
            v_caller uuid := app_private.current_user_id();
            v_decision text := LOWER(TRIM(COALESCE(p_decision, '')));
            v_clean_reason varchar(400) := NULLIF(LEFT(TRIM(COALESCE(p_reason, '')), 400), '');
            v_is_admin boolean := COALESCE(app_private.is_admin(), false);
            v_is_clinician boolean := COALESCE(app_private.is_clinician(), false);
            v_target_role text;
            v_target_status text;
            v_assigned_uid uuid;
            v_now timestamptz := NOW();
        BEGIN
            IF v_caller IS NULL THEN
                RAISE EXCEPTION 'Authentication required to review registrations' USING ERRCODE = '42501';
            END IF;

            IF v_decision NOT IN ('approve', 'reject') THEN
                RAISE EXCEPTION 'Decision must be approve or reject' USING ERRCODE = '22023';
            END IF;

            SELECT u.role, u.status
            INTO v_target_role, v_target_status
            FROM public.users u
            WHERE u.id = p_patient_user_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Patient registration not found' USING ERRCODE = 'P0002';
            END IF;

            IF v_target_role <> 'patient' THEN
                RAISE EXCEPTION 'Only patient accounts can be approved or rejected here' USING ERRCODE = '42501';
            END IF;

            IF v_target_status <> 'pending' THEN
                RAISE EXCEPTION 'Only pending registrations can be reviewed' USING ERRCODE = '22023';
            END IF;

            IF v_is_admin IS NOT TRUE THEN
                IF NOT (v_is_clinician IS TRUE AND app_private.can_clinician_review_patient(p_patient_user_id) IS TRUE) THEN
                    RAISE EXCEPTION 'Unauthorized patient registration review' USING ERRCODE = '42501';
                END IF;
            END IF;

            IF v_decision = 'approve' THEN
                UPDATE public.users
                SET status = 'active',
                    is_active = true,
                    approval_reviewed_by_user_id = v_caller,
                    approval_reviewed_at = v_now,
                    approval_rejection_reason = NULL,
                    updated_at = v_now
                WHERE public.users.id = p_patient_user_id;

                IF v_is_clinician IS TRUE AND v_is_admin IS NOT TRUE THEN
                    UPDATE public.patients
                    SET assigned_therapist_user_id = COALESCE(assigned_therapist_user_id, v_caller),
                        updated_at = v_now
                    WHERE public.patients.user_id = p_patient_user_id;
                END IF;
            ELSE
                UPDATE public.users
                SET status = 'rejected',
                    is_active = false,
                    approval_reviewed_by_user_id = v_caller,
                    approval_reviewed_at = v_now,
                    approval_rejection_reason = v_clean_reason,
                    updated_at = v_now
                WHERE public.users.id = p_patient_user_id;
            END IF;

            SELECT p.assigned_therapist_user_id
            INTO v_assigned_uid
            FROM public.patients p
            WHERE p.user_id = p_patient_user_id
            LIMIT 1;

            RETURN QUERY
            SELECT u.id, u.email, u.full_name, u.name, u.role, u.status, u.is_active,
                   u.approval_reviewed_by_user_id, u.approval_reviewed_at,
                   u.approval_rejection_reason, v_assigned_uid, u.updated_at
            FROM public.users u
            WHERE u.id = p_patient_user_id
            LIMIT 1;
        END;
        $$;
        """
    )

    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app_private FROM PUBLIC")
    op.execute("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app_private TO rehab_app_user")

    # Update SELECT RLS policies on users & patients so scoped clinicians can review
    # assigned or referral-matched registrations while unassigned registrations stay Admin-only.
    op.execute("DROP POLICY IF EXISTS users_select_policy ON public.users")
    op.execute(
        """
        CREATE POLICY users_select_policy ON public.users
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(id))
            OR app_private.can_clinician_review_patient(id)
            OR app_private.is_patient_therapist(id)
        );
        """
    )

    op.execute("DROP POLICY IF EXISTS patients_select_policy ON public.patients")
    op.execute(
        """
        CREATE POLICY patients_select_policy ON public.patients
        FOR SELECT TO rehab_app_user
        USING (
            app_private.is_admin()
            OR user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND assigned_therapist_user_id = app_private.current_user_id())
            OR app_private.can_clinician_review_patient(user_id)
        );
        """
    )


def downgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS patients_select_policy ON public.patients")
        op.execute(
            """
            CREATE POLICY patients_select_policy ON public.patients
            FOR SELECT TO rehab_app_user
            USING (
                app_private.is_admin()
                OR user_id = app_private.current_user_id()
                OR (app_private.is_clinician() AND assigned_therapist_user_id = app_private.current_user_id())
            );
            """
        )

        op.execute("DROP POLICY IF EXISTS users_select_policy ON public.users")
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
            """
        )

        op.execute("DROP FUNCTION IF EXISTS app_private.review_patient_registration(uuid, text, text)")
        op.execute("DROP FUNCTION IF EXISTS app_private.can_clinician_review_patient(uuid)")
        op.execute("DROP FUNCTION IF EXISTS app_private.register_patient_for_approval(uuid, text, text, text, text, text)")

        op.execute("DROP FUNCTION IF EXISTS app_private.get_jwt_user_profile(uuid, text)")
        op.execute(
            """
            CREATE FUNCTION app_private.get_jwt_user_profile(p_id uuid, p_legacy_id text)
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

        op.execute("DROP FUNCTION IF EXISTS app_private.get_login_challenge(text)")
        op.execute(
            """
            CREATE FUNCTION app_private.get_login_challenge(p_email text)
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
        op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app_private FROM PUBLIC")
        op.execute("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app_private TO rehab_app_user")

    with op.batch_alter_table("therapists") as batch_op:
        batch_op.drop_constraint(op.f("uq_therapists_referral_code"), type_="unique")
        batch_op.drop_column("referral_code")

    with op.batch_alter_table("patients") as batch_op:
        batch_op.drop_index("ix_patients_requested_therapist_user_id")
        batch_op.drop_constraint(op.f("fk_patients_requested_therapist_user_id_users"), type_="foreignkey")
        batch_op.drop_column("clinic_organization")
        batch_op.drop_column("requested_therapist_user_id")

    # Map any rejected registrations to disabled 'inactive' before restoring the narrower 0001 status check
    op.execute("UPDATE users SET status = 'inactive', is_active = false WHERE status = 'rejected'")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_index("ix_users_status")
        batch_op.drop_constraint(op.f("ck_users_valid_user_status"), type_="check")
        batch_op.drop_constraint(op.f("fk_users_approval_reviewed_by_user_id_users"), type_="foreignkey")
        batch_op.drop_column("approval_rejection_reason")
        batch_op.drop_column("approval_reviewed_at")
        batch_op.drop_column("approval_reviewed_by_user_id")
        batch_op.create_check_constraint(
            op.f("ck_users_valid_user_status"),
            "status IN ('active', 'inactive', 'pending')",
        )

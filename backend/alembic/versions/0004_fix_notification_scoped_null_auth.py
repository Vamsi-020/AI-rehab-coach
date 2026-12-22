"""fix_notification_scoped_null_auth

Revision ID: 0004_notif_scoped_auth
Revises: 0003_runtime_rls_policies
Create Date: 2026-12-20 22:15:00.000000

Hardens ``app_private.create_notification_scoped`` against SQL three-valued NULL
boolean logic when ``app_private.current_user_id()`` is NULL (unauthenticated).
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_notif_scoped_auth"
down_revision: Union[str, Sequence[str], None] = "0003_runtime_rls_policies"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FUNC_BODY_TEMPLATE = """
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
    {auth_block}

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

_HARDENED_AUTH_BLOCK = """
    v_allowed := COALESCE(
        app_private.current_user_id() IS NOT NULL
        AND p_recipient_user_id IS NOT NULL
        AND (
            app_private.is_admin()
            OR p_recipient_user_id = app_private.current_user_id()
            OR (app_private.is_clinician() AND app_private.is_assigned_patient(p_recipient_user_id))
            OR (app_private.current_user_role() = 'patient' AND app_private.is_patient_therapist(p_recipient_user_id))
        ),
        false
    );
    IF v_allowed IS NOT TRUE THEN
        RAISE EXCEPTION 'Insufficient privileges to emit notification for recipient' USING ERRCODE = '42501';
    END IF;
"""

_PREVIOUS_AUTH_BLOCK = """
    v_allowed := (
        app_private.is_admin()
        OR p_recipient_user_id = app_private.current_user_id()
        OR (app_private.is_clinician() AND app_private.is_assigned_patient(p_recipient_user_id))
        OR (app_private.current_user_role() = 'patient' AND app_private.is_patient_therapist(p_recipient_user_id))
    );
    IF NOT v_allowed THEN
        RAISE EXCEPTION 'Insufficient privileges to emit notification for recipient' USING ERRCODE = '42501';
    END IF;
"""

_FUNC_SIG = (
    "app_private.create_notification_scoped("
    "uuid, uuid, character varying, character varying, character varying, text, "
    "character varying, character varying, boolean)"
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(_FUNC_BODY_TEMPLATE.format(auth_block=_HARDENED_AUTH_BLOCK))
    op.execute(f"REVOKE ALL ON FUNCTION {_FUNC_SIG} FROM PUBLIC")
    op.execute(
        f"""
        DO $$
        BEGIN
            REVOKE ALL ON FUNCTION {_FUNC_SIG} FROM anon, authenticated;
        EXCEPTION WHEN undefined_object THEN
            NULL;
        END $$;
        """
    )
    op.execute(f"GRANT EXECUTE ON FUNCTION {_FUNC_SIG} TO rehab_app_user")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(_FUNC_BODY_TEMPLATE.format(auth_block=_PREVIOUS_AUTH_BLOCK))
    op.execute(f"REVOKE ALL ON FUNCTION {_FUNC_SIG} FROM PUBLIC")
    op.execute(
        f"""
        DO $$
        BEGIN
            REVOKE ALL ON FUNCTION {_FUNC_SIG} FROM anon, authenticated;
        EXCEPTION WHEN undefined_object THEN
            NULL;
        END $$;
        """
    )
    op.execute(f"GRANT EXECUTE ON FUNCTION {_FUNC_SIG} TO rehab_app_user")

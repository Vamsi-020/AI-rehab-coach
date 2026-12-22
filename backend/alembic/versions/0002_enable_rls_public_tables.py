"""enable_rls_on_public_tables

Revision ID: 0002_enable_rls
Revises: 0001_initial_schema
Create Date: 2026-12-20 15:00:00.000000
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_enable_rls"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PUBLIC_TABLES = [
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

    for table in _PUBLIC_TABLES:
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(
            f"""
            DO $$
            BEGIN
                REVOKE ALL ON TABLE public."{table}" FROM anon, authenticated;
            EXCEPTION WHEN undefined_object THEN
                NULL;
            END $$;
            """
        )

    op.execute('ALTER TABLE public."alembic_version" ENABLE ROW LEVEL SECURITY')
    op.execute(
        """
        DO $$
        BEGIN
            REVOKE ALL ON TABLE public."alembic_version" FROM anon, authenticated;
        EXCEPTION WHEN undefined_object THEN
            NULL;
        END $$;
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in reversed(_PUBLIC_TABLES):
        op.execute(f'ALTER TABLE public."{table}" DISABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE public."alembic_version" DISABLE ROW LEVEL SECURITY')

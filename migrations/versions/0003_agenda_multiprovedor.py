"""agendamentos: provedor e evento_id (Google ou Outlook)

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agendamentos") as t:
        t.alter_column(
            "google_event_id", new_column_name="evento_id",
            existing_type=sa.String(128), type_=sa.String(255),
        )
        t.add_column(
            sa.Column("provedor", sa.String(20), nullable=False, server_default="google")
        )
        t.create_index("ix_agendamentos_inicio", ["inicio"])


def downgrade() -> None:
    with op.batch_alter_table("agendamentos") as t:
        t.drop_index("ix_agendamentos_inicio")
        t.drop_column("provedor")
        t.alter_column(
            "evento_id", new_column_name="google_event_id",
            existing_type=sa.String(255), type_=sa.String(128),
        )

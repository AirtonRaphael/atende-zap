"""motivo da transferência para humano

Revision ID: 0014
Revises: 0013
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversas", sa.Column("transferida_motivo", sa.String(length=40), nullable=True)
    )


def downgrade() -> None:
    with op.batch_alter_table("conversas") as lote:
        lote.drop_column("transferida_motivo")

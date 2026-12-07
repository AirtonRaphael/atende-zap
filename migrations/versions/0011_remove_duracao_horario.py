"""remove a duração global do atendimento (agora cada serviço informa a sua)

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.drop_column("agenda_duracao_min")


def downgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.add_column(
            sa.Column("agenda_duracao_min", sa.Integer(), nullable=False, server_default="60")
        )

"""agendamento: uma reserva confirmada por início (índice único parcial) e nome do serviço

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

INDICE = "uq_agendamentos_inicio_confirmado"
FILTRO = sa.text("status = 'confirmado'")


def upgrade() -> None:
    op.add_column("agendamentos", sa.Column("servico", sa.String(120), nullable=True))
    # falha se já houver duas reservas confirmadas no mesmo início: cancele uma e rode de novo
    op.create_index(
        INDICE, "agendamentos", ["inicio"], unique=True,
        sqlite_where=FILTRO, postgresql_where=FILTRO,
    )


def downgrade() -> None:
    op.drop_index(INDICE, table_name="agendamentos")
    with op.batch_alter_table("agendamentos") as lote:
        lote.drop_column("servico")

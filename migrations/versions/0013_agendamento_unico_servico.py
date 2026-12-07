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


def _checar_duplicatas() -> None:
    """Erro amigável (e antes de mexer em qualquer coisa) se já há duas reservas confirmadas
    no mesmo início, em vez do erro cru do banco ao criar o índice único."""
    duplicados = op.get_bind().execute(sa.text(
        "SELECT inicio FROM agendamentos WHERE status = 'confirmado' "
        "GROUP BY inicio HAVING count(*) > 1 ORDER BY inicio"
    )).scalars().all()
    if duplicados:
        horarios = ", ".join(str(h) for h in duplicados)
        raise RuntimeError(
            "Há mais de uma reserva confirmada no mesmo horário de início: "
            f"{horarios}. Cancele as reservas repetidas (deixe uma por horário) e rode a "
            "migração de novo."
        )


def upgrade() -> None:
    _checar_duplicatas()
    op.add_column("agendamentos", sa.Column("servico", sa.String(120), nullable=True))
    op.create_index(
        INDICE, "agendamentos", ["inicio"], unique=True,
        sqlite_where=FILTRO, postgresql_where=FILTRO,
    )


def downgrade() -> None:
    op.drop_index(INDICE, table_name="agendamentos")
    with op.batch_alter_table("agendamentos") as lote:
        lote.drop_column("servico")

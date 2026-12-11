"""horário de funcionamento estruturado (fonte única: banco)

Revision ID: 0010
Revises: 0009
"""
import json

import sqlalchemy as sa
from alembic import op

from app.core.config import settings

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def _horario_inicial() -> str:
    """Valor inicial a partir de AGENDA_ABRE/FECHA/DIAS do .env."""
    abertos = {int(d) for d in settings.agenda_dias.split(",") if d.strip().isdigit()}

    def hhmm(valor: str) -> str:
        h, m = valor.strip().split(":")
        return f"{int(h):02d}:{int(m):02d}"

    janela = [hhmm(settings.agenda_abre), hhmm(settings.agenda_fecha)]
    return json.dumps({str(d): janela if d in abertos else None for d in range(7)})


def upgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.add_column(
            sa.Column("horario_json", sa.Text(), nullable=False, server_default="")
        )
        lote.add_column(
            sa.Column("agenda_duracao_min", sa.Integer(), nullable=False, server_default="60")
        )
    configuracao = sa.table(
        "configuracao",
        sa.column("horario_json", sa.Text),
        sa.column("agenda_duracao_min", sa.Integer),
    )
    op.execute(
        configuracao.update().values(
            horario_json=_horario_inicial(), agenda_duracao_min=settings.agenda_duracao_min
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.drop_column("agenda_duracao_min")
        lote.drop_column("horario_json")

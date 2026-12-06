"""mensagens: tokens gastos em cada resposta do bot

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("mensagens") as lote:
        lote.add_column(sa.Column("tokens_entrada", sa.Integer(), nullable=True))
        lote.add_column(sa.Column("tokens_saida", sa.Integer(), nullable=True))
        lote.add_column(sa.Column("tokens_cache", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("mensagens") as lote:
        lote.drop_column("tokens_cache")
        lote.drop_column("tokens_saida")
        lote.drop_column("tokens_entrada")

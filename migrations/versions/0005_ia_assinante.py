"""configuracao: provedor, modelo e chave de IA do assinante

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.add_column(sa.Column("llm_provedor", sa.String(20), nullable=False, server_default=""))
        lote.add_column(sa.Column("llm_modelo", sa.String(80), nullable=False, server_default=""))
        lote.add_column(
            sa.Column("llm_chave_cifrada", sa.Text(), nullable=False, server_default="")
        )


def downgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.drop_column("llm_chave_cifrada")
        lote.drop_column("llm_modelo")
        lote.drop_column("llm_provedor")

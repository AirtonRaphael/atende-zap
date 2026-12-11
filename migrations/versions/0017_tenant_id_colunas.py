"""tenant_id nullable (temporário) + FK + índice nas 8 tabelas de negócio

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

TABELAS = (
    "configuracao",
    "clientes",
    "conversas",
    "mensagens",
    "agendamentos",
    "servicos",
    "conhecimento_nos",
    "aprendizados",
)


def upgrade() -> None:
    for tabela in TABELAS:
        with op.batch_alter_table(tabela) as lote:
            lote.add_column(sa.Column("tenant_id", sa.Integer, nullable=True))
            lote.create_foreign_key(
                f"fk_{tabela}_tenant_id_tenants", "tenants", ["tenant_id"], ["id"]
            )
        op.create_index(f"ix_{tabela}_tenant_id", tabela, ["tenant_id"])


def downgrade() -> None:
    for tabela in TABELAS:
        op.drop_index(f"ix_{tabela}_tenant_id", table_name=tabela)
        with op.batch_alter_table(tabela) as lote:
            lote.drop_constraint(f"fk_{tabela}_tenant_id_tenants", type_="foreignkey")
            lote.drop_column("tenant_id")

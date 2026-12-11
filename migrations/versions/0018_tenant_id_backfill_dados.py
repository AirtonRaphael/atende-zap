"""backfill de dados: tenant_id das 8 tabelas de negócio recebe o tenant default

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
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

SLUG_DEFAULT = "default"


def upgrade() -> None:
    bind = op.get_bind()
    for tabela in TABELAS:
        bind.execute(
            sa.text(
                f"UPDATE {tabela} SET tenant_id = "
                "(SELECT id FROM tenants WHERE slug = :slug) WHERE tenant_id IS NULL"
            ),
            {"slug": SLUG_DEFAULT},
        )


def downgrade() -> None:
    bind = op.get_bind()
    for tabela in TABELAS:
        bind.execute(sa.text(f"UPDATE {tabela} SET tenant_id = NULL"))

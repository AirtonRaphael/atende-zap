"""tenant default: insere 1 tenant para acolher dados existentes antes do tenant_id

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

SLUG_DEFAULT = "default"


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT INTO tenants (slug, nome, status) VALUES (:slug, :nome, :status)"
        ),
        {"slug": SLUG_DEFAULT, "nome": "Tenant default", "status": "ativo"},
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM tenants WHERE slug = :slug"), {"slug": SLUG_DEFAULT})

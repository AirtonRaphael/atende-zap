"""usuarios.aceite_termos_em: data em que o usuário aceitou os Termos de Uso (NULL = pendente)

Revision ID: 0020
Revises: 0019
"""
import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "usuarios", sa.Column("aceite_termos_em", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    with op.batch_alter_table("usuarios") as lote:
        lote.drop_column("aceite_termos_em")

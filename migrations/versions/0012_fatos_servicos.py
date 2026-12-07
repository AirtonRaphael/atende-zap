"""dados do negócio em formulário: fatos (endereço, contato, políticas) e catálogo de serviços

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.add_column(sa.Column("fatos_json", sa.Text(), nullable=False, server_default=""))
    op.create_table(
        "servicos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nome", sa.String(120), nullable=False),
        sa.Column("preco", sa.Numeric(10, 2), nullable=True),
        sa.Column("duracao_min", sa.Integer(), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=False, server_default=""),
        sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("ordem", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("servicos")
    with op.batch_alter_table("configuracao") as lote:
        lote.drop_column("fatos_json")

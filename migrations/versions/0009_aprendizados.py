"""aprendizados do atendimento humano, pendentes de aprovação do dono

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aprendizados",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("conversa_id", sa.Integer(), sa.ForeignKey("conversas.id"), nullable=False),
        sa.Column("pergunta", sa.Text(), nullable=False),
        sa.Column("resposta", sa.Text(), nullable=False),
        sa.Column("caminho_sugerido", sa.String(300), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pendente"),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_aprendizados_conversa_id", "aprendizados", ["conversa_id"])
    op.create_index("ix_aprendizados_status", "aprendizados", ["status"])


def downgrade() -> None:
    op.drop_index("ix_aprendizados_status", table_name="aprendizados")
    op.drop_index("ix_aprendizados_conversa_id", table_name="aprendizados")
    op.drop_table("aprendizados")

"""tabelas iniciais

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

status_conversa = sa.Enum("bot", "humano", "fechada", name="status_conversa")
direcao_mensagem = sa.Enum("entrada", "saida", name="direcao_mensagem")
origem_mensagem = sa.Enum("cliente", "bot", "humano", name="origem_mensagem")


def upgrade() -> None:
    op.create_table(
        "clientes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("telefone", sa.String(32), nullable=False, unique=True),
        sa.Column("nome", sa.String(120)),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )
    op.create_table(
        "faq",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("pergunta", sa.Text, nullable=False),
        sa.Column("resposta", sa.Text, nullable=False),
        sa.Column("palavras_chave", sa.String(500), nullable=False, server_default=""),
        sa.Column("ativo", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "conversas",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("cliente_id", sa.Integer, sa.ForeignKey("clientes.id"), nullable=False),
        sa.Column("status", status_conversa, nullable=False, server_default="bot"),
        sa.Column("atualizada_em", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )
    op.create_index("ix_conversas_cliente_id", "conversas", ["cliente_id"])
    op.create_table(
        "mensagens",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("conversa_id", sa.Integer, sa.ForeignKey("conversas.id"), nullable=False),
        sa.Column("direcao", direcao_mensagem, nullable=False),
        sa.Column("origem", origem_mensagem, nullable=False),
        sa.Column("texto", sa.Text, nullable=False),
        sa.Column("wa_message_id", sa.String(128), unique=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
    )
    op.create_index("ix_mensagens_conversa_id", "mensagens", ["conversa_id"])
    op.create_table(
        "agendamentos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("cliente_id", sa.Integer, sa.ForeignKey("clientes.id"), nullable=False),
        sa.Column("google_event_id", sa.String(128)),
        sa.Column("inicio", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fim", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="confirmado"),
    )
    op.create_index("ix_agendamentos_cliente_id", "agendamentos", ["cliente_id"])


def downgrade() -> None:
    op.drop_table("agendamentos")
    op.drop_table("mensagens")
    op.drop_table("conversas")
    op.drop_table("faq")
    op.drop_table("clientes")
    origem_mensagem.drop(op.get_bind(), checkfirst=True)
    direcao_mensagem.drop(op.get_bind(), checkfirst=True)
    status_conversa.drop(op.get_bind(), checkfirst=True)

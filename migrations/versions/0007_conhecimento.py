"""base de conhecimento em árvore (rascunho/publicado); o FAQ vira texto livre

Revision ID: 0007
Revises: 0006
"""
import secrets

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _faq_como_texto(conn) -> str:
    linhas = conn.execute(
        sa.text("SELECT pergunta, resposta FROM faq WHERE ativo = :v ORDER BY id"), {"v": True}
    ).all()
    return "\n\n".join(f"P: {p}\nR: {r}" for p, r in linhas)


def upgrade() -> None:
    op.create_table(
        "conhecimento_nos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("versao", sa.String(10), nullable=False),
        sa.Column(
            "pai_id", sa.Integer(), sa.ForeignKey("conhecimento_nos.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("titulo", sa.String(120), nullable=False),
        sa.Column("conteudo", sa.Text(), nullable=False, server_default=""),
        sa.Column("ordem", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_conhecimento_nos_versao", "conhecimento_nos", ["versao"])
    with op.batch_alter_table("configuracao") as lote:
        lote.add_column(
            sa.Column("informacoes_texto", sa.Text(), nullable=False, server_default="")
        )
        lote.add_column(
            sa.Column("arvore_editada", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    conn = op.get_bind()
    texto = _faq_como_texto(conn)
    if texto:
        existe = conn.execute(sa.text("SELECT 1 FROM configuracao WHERE id = 1")).first()
        if existe:
            conn.execute(
                sa.text("UPDATE configuracao SET informacoes_texto = :t WHERE id = 1"), {"t": texto}
            )
        else:
            conn.execute(
                sa.text(
                    "INSERT INTO configuracao (id, negocio_nome, whatsapp_verify_token, "
                    "informacoes_texto) VALUES (1, 'Meu negócio', :v, :t)"
                ),
                {"v": secrets.token_urlsafe(18), "t": texto},
            )
    op.drop_table("faq")


def downgrade() -> None:
    op.create_table(
        "faq",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("pergunta", sa.Text, nullable=False),
        sa.Column("resposta", sa.Text, nullable=False),
        sa.Column("palavras_chave", sa.String(500), nullable=False, server_default=""),
        sa.Column("ativo", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    with op.batch_alter_table("configuracao") as lote:
        lote.drop_column("arvore_editada")
        lote.drop_column("informacoes_texto")
    op.drop_index("ix_conhecimento_nos_versao", table_name="conhecimento_nos")
    op.drop_table("conhecimento_nos")

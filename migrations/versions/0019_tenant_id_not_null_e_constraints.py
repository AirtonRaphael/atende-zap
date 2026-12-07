"""tenant_id NOT NULL nas 8 tabelas + constraints/índices passam a incluir tenant_id

Revision ID: 0019
Revises: 0018
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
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

INDICE_AGENDAMENTOS = "uq_agendamentos_inicio_confirmado"
FILTRO_AGENDAMENTOS = sa.text("status = 'confirmado'")


def upgrade() -> None:
    op.drop_index(INDICE_AGENDAMENTOS, table_name="agendamentos")

    for tabela in TABELAS:
        with op.batch_alter_table(tabela) as lote:
            lote.alter_column("tenant_id", existing_type=sa.Integer, nullable=False)

    # `telefone`/`wa_message_id` ficaram unique sozinhos em 0001/0001, sem nome explícito — a
    # naming_convention abaixo dá um nome determinístico à constraint anônima refletida do
    # banco, permitindo removê-la na mesma operação de batch (sqlite exige recreate da tabela).
    conv = {"uq": "uq_%(table_name)s_%(column_0_name)s"}
    with op.batch_alter_table("clientes", naming_convention=conv) as lote:
        lote.drop_constraint("uq_clientes_telefone", type_="unique")
        lote.create_unique_constraint(
            "uq_clientes_tenant_telefone", ["tenant_id", "telefone"]
        )

    with op.batch_alter_table("mensagens", naming_convention=conv) as lote:
        lote.drop_constraint("uq_mensagens_wa_message_id", type_="unique")
        lote.create_unique_constraint(
            "uq_mensagens_tenant_wa_message_id", ["tenant_id", "wa_message_id"]
        )

    op.create_index(
        INDICE_AGENDAMENTOS, "agendamentos", ["tenant_id", "inicio"], unique=True,
        sqlite_where=FILTRO_AGENDAMENTOS, postgresql_where=FILTRO_AGENDAMENTOS,
    )

    with op.batch_alter_table("configuracao") as lote:
        lote.create_unique_constraint("uq_configuracao_tenant_id", ["tenant_id"])


def downgrade() -> None:
    with op.batch_alter_table("configuracao") as lote:
        lote.drop_constraint("uq_configuracao_tenant_id", type_="unique")

    op.drop_index(INDICE_AGENDAMENTOS, table_name="agendamentos")

    with op.batch_alter_table("mensagens") as lote:
        lote.drop_constraint("uq_mensagens_tenant_wa_message_id", type_="unique")
        lote.create_unique_constraint("uq_mensagens_wa_message_id", ["wa_message_id"])

    with op.batch_alter_table("clientes") as lote:
        lote.drop_constraint("uq_clientes_tenant_telefone", type_="unique")
        lote.create_unique_constraint("uq_clientes_telefone", ["telefone"])

    op.create_index(
        INDICE_AGENDAMENTOS, "agendamentos", ["inicio"], unique=True,
        sqlite_where=FILTRO_AGENDAMENTOS, postgresql_where=FILTRO_AGENDAMENTOS,
    )

    for tabela in TABELAS:
        with op.batch_alter_table(tabela) as lote:
            lote.alter_column("tenant_id", existing_type=sa.Integer, nullable=True)

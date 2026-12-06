"""configuracao: negócio e WhatsApp no banco, segredos cifrados

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "configuracao",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("negocio_nome", sa.String(120), nullable=False),
        sa.Column("atendente_telefone", sa.String(20), nullable=False, server_default=""),
        sa.Column("whatsapp_phone_number_id", sa.String(40), nullable=False, server_default=""),
        sa.Column("whatsapp_waba_id", sa.String(40), nullable=False, server_default=""),
        sa.Column("whatsapp_api_versao", sa.String(10), nullable=False, server_default="v23.0"),
        sa.Column("whatsapp_verify_token", sa.String(64), nullable=False, server_default=""),
        sa.Column("whatsapp_token_cifrado", sa.Text(), nullable=False, server_default=""),
        sa.Column("whatsapp_app_secret_cifrado", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "atualizada_em", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("configuracao")

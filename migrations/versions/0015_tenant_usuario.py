"""tenants e usuarios: base multi-tenant (ainda sem tenant_id nas tabelas existentes)

Revision ID: 0015
Revises: 0014
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String(60), nullable=False, unique=True),
        sa.Column("nome", sa.String(160), nullable=False),
        sa.Column(
            "status", sa.Enum("trial", "ativo", "suspenso", name="status_tenant"),
            nullable=False, server_default="trial",
        ),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_tenants_slug", "tenants", ["slug"])

    op.create_table(
        "usuarios",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("email", sa.String(160), nullable=False, unique=True),
        sa.Column("senha_hash", sa.String(100), nullable=False),
        sa.Column("role", sa.Enum("admin", "assinante", name="role_usuario"), nullable=False),
        sa.Column("ativo", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint(
            "(role = 'admin' AND tenant_id IS NULL) OR (role = 'assinante' AND tenant_id IS NOT NULL)",
            name="ck_usuario_role_tenant",
        ),
    )
    op.create_index("ix_usuarios_tenant_id", "usuarios", ["tenant_id"])
    op.create_index("ix_usuarios_email", "usuarios", ["email"])


def downgrade() -> None:
    op.drop_table("usuarios")
    op.drop_table("tenants")
    # Postgres cria os tipos ENUM à parte das tabelas; DROP TABLE não os remove. Sem isto, o
    # upgrade seguinte falha com "type already exists".
    sa.Enum(name="role_usuario").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="status_tenant").drop(op.get_bind(), checkfirst=True)

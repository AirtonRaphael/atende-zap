import enum
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum, ForeignKey, String, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RoleUsuario(str, enum.Enum):
    admin = "admin"
    assinante = "assinante"


class Usuario(Base):
    """Login de quem acessa o sistema: `admin` (dono da plataforma, sem tenant) ou
    `assinante` (dono de um negócio, pertence a um tenant)."""

    __tablename__ = "usuarios"
    __table_args__ = (
        CheckConstraint(
            "(role = 'admin' AND tenant_id IS NULL) OR (role = 'assinante' AND tenant_id IS NOT NULL)",
            name="ck_usuario_role_tenant",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    senha_hash: Mapped[str] = mapped_column(String(100))
    role: Mapped[RoleUsuario] = mapped_column(Enum(RoleUsuario, name="role_usuario"))
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    aceite_termos_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

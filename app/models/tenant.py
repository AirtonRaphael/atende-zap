import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StatusTenant(str, enum.Enum):
    trial = "trial"
    ativo = "ativo"
    suspenso = "suspenso"


class Tenant(Base):
    """Um assinante da plataforma (microempreendedor): dados próprios, IA própria, WhatsApp próprio."""

    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    nome: Mapped[str] = mapped_column(String(160))
    status: Mapped[StatusTenant] = mapped_column(
        Enum(StatusTenant, name="status_tenant"), default=StatusTenant.trial
    )
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

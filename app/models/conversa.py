import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StatusConversa(str, enum.Enum):
    bot = "bot"
    humano = "humano"
    fechada = "fechada"


class Conversa(Base):
    __tablename__ = "conversas"
    __table_args__ = (Index("ix_conversas_tenant_id_status", "tenant_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"), index=True)
    status: Mapped[StatusConversa] = mapped_column(
        Enum(StatusConversa, name="status_conversa"), default=StatusConversa.bot
    )
    # respostas seguidas em que o bot não soube responder; 2 = transfere para humano
    falhas_seguidas: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # quando passou para atendimento humano (None enquanto estiver no bot)
    transferida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # valor de MotivoTransferencia (app/services/handoff.py); None enquanto estiver no bot
    transferida_motivo: Mapped[str | None] = mapped_column(String(40))

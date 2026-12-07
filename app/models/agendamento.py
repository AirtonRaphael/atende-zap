from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Agendamento(Base):
    __tablename__ = "agendamentos"
    __table_args__ = (
        # duas reservas confirmadas no MESMO início (do MESMO tenant) são impossíveis (barra a
        # corrida entre chamadas simultâneas com o mesmo início); cancelados não contam. Não
        # barra sobreposição com inícios diferentes (10:00-11:00 e 10:30-11:30 simultâneas)
        Index(
            "uq_agendamentos_inicio_confirmado", "tenant_id", "inicio", unique=True,
            sqlite_where=text("status = 'confirmado'"),
            postgresql_where=text("status = 'confirmado'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"), index=True)
    provedor: Mapped[str] = mapped_column(String(20), default="google")  # google | outlook | fake
    evento_id: Mapped[str | None] = mapped_column(String(255))  # id do evento no provedor
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    fim: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="confirmado")
    servico: Mapped[str | None] = mapped_column(String(120), nullable=True)  # do catálogo

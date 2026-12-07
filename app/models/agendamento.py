from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Agendamento(Base):
    __tablename__ = "agendamentos"
    __table_args__ = (
        # duas reservas confirmadas no mesmo início são impossíveis (barra a corrida entre
        # chamadas simultâneas); cancelados não contam
        Index(
            "uq_agendamentos_inicio_confirmado", "inicio", unique=True,
            sqlite_where=text("status = 'confirmado'"),
            postgresql_where=text("status = 'confirmado'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"), index=True)
    provedor: Mapped[str] = mapped_column(String(20), default="google")  # google | outlook | fake
    evento_id: Mapped[str | None] = mapped_column(String(255))  # id do evento no provedor
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    fim: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="confirmado")
    servico: Mapped[str | None] = mapped_column(String(120), nullable=True)  # do catálogo

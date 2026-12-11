from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Aprendizado(Base):
    """Par pergunta/resposta tirado do atendimento humano, à espera da aprovação do dono.

    `status`: "pendente" | "aprovado" | "descartado".
    """

    __tablename__ = "aprendizados"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    conversa_id: Mapped[int] = mapped_column(ForeignKey("conversas.id"), index=True)
    pergunta: Mapped[str] = mapped_column(Text)
    resposta: Mapped[str] = mapped_column(Text)
    caminho_sugerido: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="pendente", index=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

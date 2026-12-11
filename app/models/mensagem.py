import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Direcao(str, enum.Enum):
    entrada = "in"
    saida = "out"


class Origem(str, enum.Enum):
    cliente = "cliente"
    bot = "bot"
    humano = "humano"


class Mensagem(Base):
    __tablename__ = "mensagens"
    __table_args__ = (
        UniqueConstraint("tenant_id", "wa_message_id", name="uq_mensagens_tenant_wa_message_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    conversa_id: Mapped[int] = mapped_column(ForeignKey("conversas.id"), index=True)
    direcao: Mapped[Direcao] = mapped_column(Enum(Direcao, name="direcao_mensagem"))
    origem: Mapped[Origem] = mapped_column(Enum(Origem, name="origem_mensagem"))
    texto: Mapped[str] = mapped_column(Text)
    # unique (por tenant): idempotência quando a Meta reenvia o webhook
    wa_message_id: Mapped[str | None] = mapped_column(String(128))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # tokens gastos nesta resposta do bot (soma das rodadas); None = não passou pelo agente
    tokens_entrada: Mapped[int | None] = mapped_column(Integer)
    tokens_saida: Mapped[int | None] = mapped_column(Integer)
    tokens_cache: Mapped[int | None] = mapped_column(Integer)

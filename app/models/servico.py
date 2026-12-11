from decimal import Decimal

from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, String, Text, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Servico(Base):
    """Serviço do catálogo: nome, preço (NULL = sob consulta) e duração em minutos."""

    __tablename__ = "servicos"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    nome: Mapped[str] = mapped_column(String(120))
    preco: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    duracao_min: Mapped[int] = mapped_column(Integer)
    descricao: Mapped[str] = mapped_column(Text, default="", server_default="")
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    ordem: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class NoConhecimento(Base):
    """Nó da base de conhecimento (árvore). `versao` é "rascunho" ou "publicado"."""

    __tablename__ = "conhecimento_nos"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    versao: Mapped[str] = mapped_column(String(10), index=True)
    pai_id: Mapped[int | None] = mapped_column(
        ForeignKey("conhecimento_nos.id", ondelete="CASCADE"), nullable=True
    )
    titulo: Mapped[str] = mapped_column(String(120))
    conteudo: Mapped[str] = mapped_column(Text, default="")
    ordem: Mapped[int] = mapped_column(default=0)

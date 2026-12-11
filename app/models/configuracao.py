from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Configuracao(Base):
    """Uma config por tenant (`UniqueConstraint(tenant_id)`)."""

    __tablename__ = "configuracao"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_configuracao_tenant_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    negocio_nome: Mapped[str] = mapped_column(String(120), default="Meu negócio")
    atendente_telefone: Mapped[str] = mapped_column(String(20), default="")
    whatsapp_phone_number_id: Mapped[str] = mapped_column(String(40), default="")
    whatsapp_waba_id: Mapped[str] = mapped_column(String(40), default="")
    whatsapp_api_versao: Mapped[str] = mapped_column(String(10), default="v23.0")
    whatsapp_verify_token: Mapped[str] = mapped_column(String(64), default="")
    whatsapp_token_cifrado: Mapped[str] = mapped_column(Text, default="")
    whatsapp_app_secret_cifrado: Mapped[str] = mapped_column(Text, default="")
    llm_provedor: Mapped[str] = mapped_column(String(20), default="")  # "" = IA não configurada
    llm_modelo: Mapped[str] = mapped_column(String(80), default="")
    llm_chave_cifrada: Mapped[str] = mapped_column(Text, default="")
    informacoes_texto: Mapped[str] = mapped_column(Text, default="")
    arvore_editada: Mapped[bool] = mapped_column(Boolean, default=False)
    # {"0": ["09:00","18:00"], ..., "6": null}: segunda=0 ... domingo=6; null = fechado
    horario_json: Mapped[str] = mapped_column(Text, default="", server_default="")
    # {chave: texto} com os dados do formulário "Dados do negócio" (endereço, contato etc.)
    fatos_json: Mapped[str] = mapped_column(Text, default="", server_default="")
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

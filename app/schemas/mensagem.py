from enum import StrEnum

from pydantic import BaseModel, Field


class MensagemEntrada(BaseModel):
    """Payload normalizado pelo n8n a partir do webhook da Meta."""

    telefone: str = Field(pattern=r"^\d{10,15}$", description="Somente dígitos, com DDI")
    texto: str = Field(min_length=1, max_length=4096)
    wa_message_id: str = Field(min_length=1, max_length=128)
    nome: str | None = Field(default=None, max_length=120)


class Acao(StrEnum):
    responder = "responder"  # n8n envia `texto` ao cliente
    transferir = "transferir"  # n8n envia `texto` ao cliente e avisa o atendente
    aguardar_humano = "aguardar_humano"  # conversa com humano: bot não responde
    ignorar = "ignorar"  # mensagem repetida (webhook reenviado)


class MensagemSaida(BaseModel):
    acao: Acao
    telefone: str
    conversa_id: int | None = None
    texto: str | None = None

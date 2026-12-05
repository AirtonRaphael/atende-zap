from datetime import datetime

from pydantic import BaseModel

from app.models.conversa import StatusConversa


class ConversaOut(BaseModel):
    id: int
    cliente_id: int
    telefone: str
    nome: str | None
    status: StatusConversa
    atualizada_em: datetime

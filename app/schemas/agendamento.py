from datetime import datetime

from pydantic import AwareDatetime, BaseModel, Field


class AgendamentoEntrada(BaseModel):
    telefone: str = Field(pattern=r"^\d{10,15}$")
    inicio: AwareDatetime = Field(description="ISO 8601 com fuso, ex.: 2026-12-10T19:00:00-03:00")
    nome: str | None = Field(default=None, max_length=120)
    duracao_min: int | None = Field(default=None, ge=15, le=480)


class AgendamentoOut(BaseModel):
    id: int
    telefone: str
    nome: str | None
    provedor: str
    evento_id: str | None
    inicio: datetime
    fim: datetime
    status: str
    servico: str | None = None

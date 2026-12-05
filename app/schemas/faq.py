from pydantic import BaseModel, ConfigDict, Field


class FaqBase(BaseModel):
    pergunta: str = Field(min_length=1)
    resposta: str = Field(min_length=1)
    palavras_chave: str = ""
    ativo: bool = True


class FaqCreate(FaqBase):
    pass


class FaqUpdate(BaseModel):
    pergunta: str | None = Field(default=None, min_length=1)
    resposta: str | None = Field(default=None, min_length=1)
    palavras_chave: str | None = None
    ativo: bool | None = None


class FaqOut(FaqBase):
    model_config = ConfigDict(from_attributes=True)

    id: int

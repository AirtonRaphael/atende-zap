import secrets
from functools import lru_cache
from typing import Annotated

from fastapi import Header, HTTPException, status

from app.core.config import settings
from app.integrations.calendario import CalendarClient, criar_calendario
from app.llm import LLM, criar_llm


@lru_cache
def get_llm() -> LLM:
    return criar_llm()


@lru_cache
def get_calendario() -> CalendarClient:
    return criar_calendario()


def exigir_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    """Protege a API JSON. Sem API_TOKEN configurado, libera (dev local)."""
    esperado = settings.api_token
    if not esperado:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key.encode(), esperado.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "X-API-Key inválida")

import secrets
from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.cripto import ChaveAusente, SegredoIlegivel
from app.db.session import get_session
from app.integrations.calendario import CalendarClient, criar_calendario
from app.integrations.whatsapp import WhatsAppClient, WhatsAppError
from app.llm import LLM, IaNaoConfigurada, LLMError, Provedor, criar_llm_provedor
from app.models.configuracao import Configuracao
from app.services import configuracao


def get_llm(session: Annotated[Session, Depends(get_session)]) -> LLM:
    """LLM do assinante, montado a cada requisição (a chave pode mudar a qualquer momento)."""
    cfg = configuracao.obter(session)
    try:
        return criar_llm_provedor(
            Provedor(cfg.llm_provedor), configuracao.llm_chave(cfg), cfg.llm_modelo
        )
    except (ValueError, LLMError, SegredoIlegivel, ChaveAusente):
        return IaNaoConfigurada()


def get_llm_organizador(session: Annotated[Session, Depends(get_session)]) -> LLM:
    """Como `get_llm`, com teto de saída e prazo maiores para o organizador."""
    cfg = configuracao.obter(session)
    try:
        return criar_llm_provedor(
            Provedor(cfg.llm_provedor),
            configuracao.llm_chave(cfg),
            cfg.llm_modelo,
            max_tokens=settings.organizador_max_tokens,
            timeout=settings.organizador_timeout,
        )
    except (ValueError, LLMError, SegredoIlegivel, ChaveAusente):
        return IaNaoConfigurada()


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


def exigir_api_key_estrita(x_api_key: Annotated[str | None, Header()] = None) -> None:
    """Rotas /whatsapp enviam mensagens de verdade: sem API_TOKEN, ficam fechadas (503)."""
    if not settings.api_token:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Defina API_TOKEN no .env para usar as rotas do WhatsApp",
        )
    exigir_api_key(x_api_key)


def get_whatsapp_http() -> httpx.Client | None:
    """None = cliente HTTP real; os testes sobrescrevem com um MockTransport."""
    return None


def criar_whatsapp(cfg: Configuracao, http: httpx.Client | None) -> WhatsAppClient:
    try:
        segredo = configuracao.token(cfg)
    except (SegredoIlegivel, ChaveAusente):
        raise WhatsAppError("Token ilegível: cole o token de novo em Configurações") from None
    if not segredo or not cfg.whatsapp_phone_number_id:
        raise WhatsAppError("WhatsApp não configurado")
    return WhatsAppClient(
        segredo, cfg.whatsapp_phone_number_id, cfg.whatsapp_api_versao, client=http
    )

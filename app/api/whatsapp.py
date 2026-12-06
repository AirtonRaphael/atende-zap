"""Rotas que o n8n usa para falar com o WhatsApp sem guardar segredos."""
import json
import secrets
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import criar_whatsapp, get_whatsapp_http
from app.core.config import settings
from app.core.cripto import ChaveAusente, SegredoIlegivel
from app.db.session import get_session
from app.integrations.whatsapp import WhatsAppError, assinatura_valida
from app.services import configuracao

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])


class VerificarIn(BaseModel):
    modo: str = ""
    token: str = ""


class EnviarIn(BaseModel):
    telefone: str = Field(pattern=r"^\d{10,15}$")
    texto: str = Field(min_length=1, max_length=4096)


@router.post("/webhook/verificar")
def verificar(dados: VerificarIn, session: Annotated[Session, Depends(get_session)]):
    cfg = configuracao.obter(session)
    esperado = cfg.whatsapp_verify_token
    valido = (
        dados.modo == "subscribe"
        and bool(esperado)
        and secrets.compare_digest(dados.token.encode(), esperado.encode())
    )
    return {"valido": valido}


@router.post("/webhook/validar")
async def validar(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    x_hub_signature_256: Annotated[str | None, Header()] = None,
):
    corpo = await request.body()
    cfg = configuracao.obter(session)
    try:
        segredo = configuracao.app_secret(cfg)
    except (SegredoIlegivel, ChaveAusente):
        segredo = ""
    valida = assinatura_valida(corpo, x_hub_signature_256, segredo)
    body = None
    if valida:
        try:
            body = json.loads(corpo)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            body = None
    return {
        "valida": valida,
        "body": body,
        "atendente_telefone": cfg.atendente_telefone,
        "painel_url": settings.painel_url,
    }


@router.post("/enviar")
def enviar(
    dados: EnviarIn,
    session: Annotated[Session, Depends(get_session)],
    http: Annotated[httpx.Client | None, Depends(get_whatsapp_http)],
):
    try:
        cliente = criar_whatsapp(configuracao.obter(session), http)
        wamid = cliente.enviar_texto(dados.telefone, dados.texto)
    except WhatsAppError as e:
        return JSONResponse({"erro": e.mensagem}, status_code=502)
    return {"wamid": wamid}

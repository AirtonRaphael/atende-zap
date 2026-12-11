"""Rotas que o n8n usa para falar com o WhatsApp sem guardar segredos."""
import json
import secrets
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import criar_whatsapp, exigir_tenant_ativo_slug, get_tenant_por_slug, get_whatsapp_http
from app.core.config import settings
from app.core.cripto import ChaveAusente, SegredoIlegivel
from app.db.session import get_session
from app.integrations.whatsapp import WhatsAppError, assinatura_valida
from app.models.tenant import StatusTenant, Tenant
from app.services import configuracao

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])
SessionDep = Annotated[Session, Depends(get_session)]
TenantSlugDep = Annotated[Tenant, Depends(get_tenant_por_slug)]
TenantAtivoDep = Annotated[Tenant, Depends(exigir_tenant_ativo_slug)]


class VerificarIn(BaseModel):
    modo: str = ""
    token: str = ""


class EnviarIn(BaseModel):
    telefone: str = Field(pattern=r"^\d{10,15}$")
    texto: str = Field(min_length=1, max_length=4096)


@router.post("/webhook/{tenant_slug}/verificar")
def verificar(dados: VerificarIn, session: SessionDep, tenant: TenantSlugDep):
    # Suspenso: também devolve "inválido", silenciosamente (sem 403) — a Meta chama isto só
    # na configuração do webhook, mas não há motivo para expor o status do tenant aqui.
    if tenant.status == StatusTenant.suspenso:
        return {"valido": False}
    cfg = configuracao.obter(session, tenant.id)
    esperado = cfg.whatsapp_verify_token
    valido = (
        dados.modo == "subscribe"
        and bool(esperado)
        and secrets.compare_digest(dados.token.encode(), esperado.encode())
    )
    return {"valido": valido}


@router.post("/webhook/{tenant_slug}/validar")
async def validar(
    request: Request,
    session: SessionDep,
    tenant: TenantSlugDep,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
):
    corpo = await request.body()
    # Meta reenvia em loop se receber erro: tenant suspenso responde 200 "inválido" mesmo assim.
    if tenant.status == StatusTenant.suspenso:
        return {
            "valida": False, "body": None, "atendente_telefone": "", "painel_url": settings.painel_url,
        }
    cfg = configuracao.obter(session, tenant.id)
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


@router.post("/{tenant_slug}/enviar")
def enviar(
    dados: EnviarIn,
    session: SessionDep,
    tenant: TenantAtivoDep,
    http: Annotated[httpx.Client | None, Depends(get_whatsapp_http)],
):
    try:
        cliente = criar_whatsapp(configuracao.obter(session, tenant.id), http)
        wamid = cliente.enviar_texto(dados.telefone, dados.texto)
    except WhatsAppError as e:
        return JSONResponse({"erro": e.mensagem}, status_code=502)
    return {"wamid": wamid}

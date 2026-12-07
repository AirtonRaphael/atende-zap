import secrets
from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import Cookie, Depends, Header, HTTPException, Path, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.cripto import ChaveAusente, SegredoIlegivel
from app.core.jwt import TokenInvalido, decodificar
from app.db.session import get_session
from app.integrations.calendario import CalendarClient, criar_calendario
from app.integrations.whatsapp import WhatsAppClient, WhatsAppError
from app.llm import LLM, IaNaoConfigurada, LLMError, Provedor, criar_llm_provedor
from app.models.configuracao import Configuracao
from app.models.tenant import StatusTenant, Tenant
from app.models.usuario import RoleUsuario, Usuario
from app.services import configuracao, tenants


def get_usuario_atual(
    session: Annotated[Session, Depends(get_session)],
    access_token: Annotated[str | None, Cookie()] = None,
) -> Usuario:
    """Painel: exige o cookie `access_token` com um JWT de access válido."""
    if not access_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Não autenticado")
    try:
        claims = decodificar(access_token)
    except TokenInvalido as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida") from exc
    if claims.get("type") != "access":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida")
    usuario = session.get(Usuario, int(claims["sub"]))
    if usuario is None or not usuario.ativo:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida")
    return usuario


def exigir_admin(usuario: Annotated[Usuario, Depends(get_usuario_atual)]) -> Usuario:
    if usuario.role != RoleUsuario.admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Restrito ao administrador")
    return usuario


def get_tenant_atual(
    usuario: Annotated[Usuario, Depends(get_usuario_atual)],
    session: Annotated[Session, Depends(get_session)],
) -> Tenant:
    """Painel do assinante: o tenant é o do usuário logado (nunca da URL)."""
    if usuario.role != RoleUsuario.assinante or usuario.tenant_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Restrito ao assinante")
    tenant = session.get(Tenant, usuario.tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida")
    return tenant


class TermosNaoAceitos(Exception):
    """Assinante logado mas ainda não aceitou os Termos de Uso: painel.py redireciona para /termos."""


def exigir_tenant_ativo(
    tenant: Annotated[Tenant, Depends(get_tenant_atual)],
    usuario: Annotated[Usuario, Depends(get_usuario_atual)],
) -> Tenant:
    if usuario.aceite_termos_em is None:
        raise TermosNaoAceitos()
    if tenant.status == StatusTenant.suspenso:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Conta suspensa")
    return tenant


def get_tenant_por_slug(
    tenant_slug: Annotated[str, Path()],
    session: Annotated[Session, Depends(get_session)],
) -> Tenant:
    """n8n/webhook: o tenant vem do slug na URL, não de um login."""
    tenant = tenants.obter_por_slug(session, tenant_slug)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant não encontrado")
    return tenant


def exigir_tenant_ativo_slug(tenant: Annotated[Tenant, Depends(get_tenant_por_slug)]) -> Tenant:
    """Como `exigir_tenant_ativo`, mas resolvido pelo slug (n8n). Quem chama decide o que
    fazer com a suspensão: o webhook da Meta precisa responder 200 mesmo suspenso (silencioso,
    para a Meta não reenviar em loop); as demais rotas do n8n podem propagar o 403."""
    if tenant.status == StatusTenant.suspenso:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Conta suspensa")
    return tenant


def montar_llm(
    session: Session, tenant_id: int, *, max_tokens: int | None = None, timeout: float | None = None
) -> LLM:
    """LLM do tenant, montado a cada requisição (a chave pode mudar a qualquer momento)."""
    cfg = configuracao.obter(session, tenant_id)
    kwargs = {}
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens
    if timeout is not None:
        kwargs["timeout"] = timeout
    try:
        return criar_llm_provedor(
            Provedor(cfg.llm_provedor), configuracao.llm_chave(cfg), cfg.llm_modelo, **kwargs
        )
    except (ValueError, LLMError, SegredoIlegivel, ChaveAusente):
        return IaNaoConfigurada()


def get_llm(
    session: Annotated[Session, Depends(get_session)],
    tenant: Annotated[Tenant, Depends(get_tenant_atual)],
) -> LLM:
    """Painel do assinante (JWT): a IA do tenant logado."""
    return montar_llm(session, tenant.id)


def get_llm_organizador(
    session: Annotated[Session, Depends(get_session)],
    tenant: Annotated[Tenant, Depends(get_tenant_atual)],
) -> LLM:
    """Como `get_llm`, com teto de saída e prazo maiores para o organizador."""
    return montar_llm(
        session, tenant.id,
        max_tokens=settings.organizador_max_tokens, timeout=settings.organizador_timeout,
    )


def get_llm_webhook(
    session: Annotated[Session, Depends(get_session)],
    tenant: Annotated[Tenant, Depends(get_tenant_por_slug)],
) -> LLM:
    """Rotas do n8n (tenant pelo slug da URL, sem login)."""
    return montar_llm(session, tenant.id)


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

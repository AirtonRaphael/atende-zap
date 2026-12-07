"""Painel web do atendente: lista de conversas, histórico e devolver para o bot.

As telas de Configurações ficam em `painel_config`; o layout (barra lateral) é comum."""
import logging
import re
from datetime import date
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    criar_whatsapp,
    exigir_tenant_ativo,
    get_llm,
    get_usuario_atual,
    get_whatsapp_http,
)
from app.core.config import settings
from app.db.session import get_session
from app.integrations.whatsapp import WhatsAppError
from app.llm import LLM
from app.models import Aprendizado, Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.tenant import StatusTenant, Tenant
from app.services import aprendizado, configuracao, handoff, painel_conversas, prontidao, tenants

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
STATIC_DIR = Path(__file__).parent.parent / "static"


def versao_estatica(nome: str) -> int:
    """Data de modificação do arquivo estático: vai na URL (?v=) para o navegador não
    reaproveitar CSS/JS antigo depois de uma atualização."""
    try:
        return int((STATIC_DIR / nome).stat().st_mtime)
    except OSError:
        return 0


templates.env.globals["versao_estatica"] = versao_estatica


def _origem(url: str) -> str:
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc}".lower() if partes.scheme and partes.netloc else ""


def proteger_csrf(request: Request) -> None:
    """O HTTP Basic é reenviado pelo navegador em qualquer site: barra POST vindo de outra origem.

    Sem Origin nem Referer (curl, testes) a requisição passa; o navegador sempre manda um deles.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    enviado = request.headers.get("origin") or request.headers.get("referer")
    if enviado is None:
        return
    permitidas = {_origem(str(request.url)), _origem(settings.painel_url)}
    if _origem(enviado) not in permitidas:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Origem não permitida")


router = APIRouter(
    prefix="/painel", tags=["painel"], dependencies=[Depends(proteger_csrf)]
)
SessionDep = Annotated[Session, Depends(get_session)]
TenantDep = Annotated[Tenant, Depends(exigir_tenant_ativo)]


BARRA_MAX = painel_conversas.BARRA_MAX
COOKIE_FILTRO = "filtro_barra"


def normalizar_filtro(valor: str | None) -> str:
    return painel_conversas.normalizar_filtro(valor)


def filtro_da_requisicao(request: Request, status: str | None = None) -> str:
    """O parâmetro `status` (se enviado) vale mais que o cookie; ambos são validados."""
    if status is not None:
        return normalizar_filtro(status)
    return normalizar_filtro(request.cookies.get(COOKIE_FILTRO))


def barra_lateral(session: Session, tenant_id: int, filtro: str = "todas") -> list[dict]:
    return painel_conversas.barra_lateral(session, tenant_id, filtro)


def aviso_trial(tenant: Tenant) -> dict | None:
    """Banner do painel quando o trial está a 1 dia do corte ou já venceu (antes de o cron
    `verificar_trials` suspender o tenant)."""
    if tenant.status != StatusTenant.trial:
        return None
    expira = tenants.trial_expira_em(tenant)
    if expira is None or (expira - date.today()).days > 1:
        return None
    return {"expirado": expira < date.today(), "data": expira}


def contexto(session: Session, tenant: Tenant, request: Request, **extra) -> dict:
    """Dados comuns a todas as telas: nome do negócio e barra lateral (com o filtro do cookie)."""
    tenant_id = tenant.id
    filtro = filtro_da_requisicao(request)
    usuario = get_usuario_atual(session, request.cookies.get("access_token"))
    return {
        "negocio": configuracao.obter(session, tenant_id).negocio_nome,
        "usuario": {"email": usuario.email},
        "barra": barra_lateral(session, tenant_id, filtro),
        "filtro_barra": filtro,
        "contagens": painel_conversas.contagens(session, tenant_id),
        "avisos_config": prontidao.avisos(session, tenant_id),
        "aprendizados_pendentes": aprendizado.contar_pendentes(session, tenant_id),
        "aviso_trial": aviso_trial(tenant),
        **extra,
    }


@router.get("", response_class=HTMLResponse)
def lista(
    request: Request,
    session: SessionDep,
    tenant: TenantDep,
    filtro_q: Annotated[str | None, Query(alias="status")] = None,
):
    """Sem lista própria: abre a conversa do topo da barra lateral (ou mostra o estado vazio)."""
    filtro = filtro_da_requisicao(request, filtro_q)
    topo = barra_lateral(session, tenant.id, filtro)[:1]
    if topo:
        return RedirectResponse(
            f"/painel/conversas/{topo[0]['conversa'].id}", status.HTTP_303_SEE_OTHER
        )
    return templates.TemplateResponse(
        request, "lista.html", contexto(session, tenant, request, filtro=filtro)
    )


def _conversa_ou_404(session: Session, tenant_id: int, conversa_id: int) -> Conversa:
    conversa = session.get(Conversa, conversa_id)
    if conversa is None or conversa.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")
    return conversa


@router.get("/conversas/{conversa_id}", response_class=HTMLResponse)
def detalhe(
    request: Request, conversa_id: int, session: SessionDep, tenant: TenantDep,
    msg: str | None = None,
) -> HTMLResponse:
    conversa = _conversa_ou_404(session, tenant.id, conversa_id)
    aviso = None
    if msg == "aprendizados":  # texto fixo; só o número vem do banco, nunca da URL
        n = session.scalar(
            select(func.count()).select_from(Aprendizado).where(
                Aprendizado.conversa_id == conversa_id,
                Aprendizado.status == aprendizado.PENDENTE,
            )
        )
        if n:
            aviso = f"{n} aprendizado(s) para revisar em Configurações > Aprendizados"
    mensagens = session.scalars(
        select(Mensagem).where(Mensagem.conversa_id == conversa_id).order_by(Mensagem.id)
    ).all()
    return templates.TemplateResponse(
        request,
        "conversa.html",
        contexto(
            session,
            tenant,
            request,
            conversa=conversa,
            cliente=session.get(Cliente, conversa.cliente_id),
            mensagens=mensagens,
            ativa_id=conversa_id,
            aviso=aviso,
            motivo_transferencia=handoff.rotulo_motivo(conversa.transferida_motivo),
        ),
    )


@router.post("/conversas/{conversa_id}/devolver-bot")
def devolver_bot(
    conversa_id: int, session: SessionDep, tenant: TenantDep,
    llm: Annotated[LLM, Depends(get_llm)],
) -> RedirectResponse:
    conversa = _conversa_ou_404(session, tenant.id, conversa_id)
    criados = 0
    if conversa.status == StatusConversa.humano:
        try:  # aprender com o atendimento nunca impede de devolver a conversa
            criados = aprendizado.gerar_ao_devolver(session, tenant.id, llm, conversa)
        except Exception:
            session.rollback()
            logger.warning("Falha ao gerar aprendizados da conversa %s", conversa_id)
            criados = 0
        conversa = _conversa_ou_404(session, tenant.id, conversa_id)
        handoff.devolver_bot(conversa)
        session.commit()
    destino = f"/painel/conversas/{conversa_id}" + ("?msg=aprendizados" if criados else "")
    # 303: o navegador volta para a conversa com GET (padrão Post/Redirect/Get)
    return RedirectResponse(destino, status.HTTP_303_SEE_OTHER)


ERRO_JANELA_24H = (
    "Passaram mais de 24 h desde a última mensagem do cliente; "
    "o WhatsApp só permite responder dentro desse prazo."
)
CODIGO_FORA_DA_JANELA = 131047
HttpDep = Annotated[httpx.Client | None, Depends(get_whatsapp_http)]
TEXTO_MAX = 4096


async def _formulario(request: Request) -> dict[str, str]:
    """Lê application/x-www-form-urlencoded sem depender do python-multipart."""
    corpo = (await request.body()).decode("utf-8", "replace")
    return {k: v[-1] for k, v in parse_qs(corpo, keep_blank_values=True).items()}


Formulario = Annotated[dict[str, str], Depends(_formulario)]


@router.post("/conversas/{conversa_id}/mensagens")
def enviar_mensagem(
    conversa_id: int,
    session: SessionDep,
    tenant: TenantDep,
    http: HttpDep,
    form: Formulario,
) -> JSONResponse:
    """Atendente responde pelo painel: assume a conversa, envia pela Meta e grava."""
    conversa = _conversa_ou_404(session, tenant.id, conversa_id)
    texto = form.get("texto", "").strip()
    if not 1 <= len(texto) <= TEXTO_MAX:
        raise HTTPException(422, "Texto de 1 a 4096 caracteres")
    cliente = session.get(Cliente, conversa.cliente_id)
    if conversa.status == StatusConversa.bot:
        # o bot não responde por cima do atendente
        handoff.transferir(conversa, handoff.MotivoTransferencia.atendente_assumiu)
        session.commit()
    # Se a Meta recusar o envio abaixo, a conversa fica em `humano` de propósito: o atendente
    # assumiu, o erro aparece na tela e "Devolver para o bot" continua disponível.
    try:
        whatsapp = criar_whatsapp(configuracao.obter(session, tenant.id), http)
        wamid = whatsapp.enviar_texto(cliente.telefone, texto)
    except WhatsAppError as e:
        erro = ERRO_JANELA_24H if e.codigo == CODIGO_FORA_DA_JANELA else e.mensagem
        return JSONResponse({"ok": False, "erro": erro})
    mensagem = painel_conversas.registrar_mensagem_humana(session, tenant.id, conversa, texto, wamid)
    session.commit()
    return JSONResponse({"ok": True, "id": mensagem.id})


@router.get("/conversas/{conversa_id}/novas")
def novas_mensagens(
    request: Request, conversa_id: int, session: SessionDep, tenant: TenantDep, depois: int = 0
) -> JSONResponse:
    """Mensagens com id maior que `depois` (HTML pronto) e o status atual da conversa."""
    conversa = _conversa_ou_404(session, tenant.id, conversa_id)
    mensagens = session.scalars(
        select(Mensagem)
        .where(Mensagem.conversa_id == conversa_id, Mensagem.id > depois)
        .order_by(Mensagem.id)
    ).all()
    html = templates.get_template("_mensagens.html").render(mensagens=mensagens)
    return JSONResponse({"status": conversa.status.value, "html": html})


@router.get("/barra", response_class=HTMLResponse)
def barra(
    request: Request,
    session: SessionDep,
    tenant: TenantDep,
    ativa: str = "",
    filtro_q: Annotated[str | None, Query(alias="status")] = None,
) -> HTMLResponse:
    """Chips + lista lateral de conversas (atualizada por polling e ao trocar o filtro)."""
    ativa_id = int(ativa) if re.fullmatch(r"[0-9]{1,18}", ativa) else None
    filtro = filtro_da_requisicao(request, filtro_q)
    return templates.TemplateResponse(
        request,
        "_barra_lista.html",
        {
            "barra": barra_lateral(session, tenant.id, filtro),
            "ativa_id": ativa_id,
            "filtro_barra": filtro,
            "contagens": painel_conversas.contagens(session, tenant.id),
        },
    )

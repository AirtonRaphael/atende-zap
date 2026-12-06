"""Painel web do atendente: lista de conversas, histórico e devolver para o bot."""
import secrets
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import criar_whatsapp, get_whatsapp_http
from app.core.config import settings
from app.core.cripto import ChaveAusente
from app.db.session import get_session
from app.integrations.whatsapp import WhatsAppError
from app.models import Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.services import configuracao, handoff

templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
basic = HTTPBasic(realm="Painel")


def autenticar(cred: Annotated[HTTPBasicCredentials, Depends(basic)]) -> str:
    senha = settings.painel_senha
    ok = bool(senha) and (
        secrets.compare_digest(cred.username.encode(), settings.painel_usuario.encode())
        & secrets.compare_digest(cred.password.encode(), senha.encode())
    )
    if not ok:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Credenciais inválidas",
            headers={"WWW-Authenticate": 'Basic realm="Painel"'},
        )
    return cred.username


router = APIRouter(prefix="/painel", tags=["painel"], dependencies=[Depends(autenticar)])
SessionDep = Annotated[Session, Depends(get_session)]


def _contagens(session: Session) -> dict[str, int]:
    linhas = session.execute(select(Conversa.status, func.count()).group_by(Conversa.status))
    contagem = {s.value: 0 for s in StatusConversa}
    contagem.update({st.value: n for st, n in linhas})
    contagem["todas"] = sum(contagem.values())
    return contagem


@router.get("", response_class=HTMLResponse)
def lista(
    request: Request, session: SessionDep, status: StatusConversa | None = None
) -> HTMLResponse:
    ultima = (
        select(Mensagem.conversa_id, func.max(Mensagem.id).label("msg_id"))
        .group_by(Mensagem.conversa_id)
        .subquery()
    )
    stmt = (
        select(Conversa, Cliente, Mensagem)
        .join(Cliente, Cliente.id == Conversa.cliente_id)
        .outerjoin(ultima, ultima.c.conversa_id == Conversa.id)
        .outerjoin(Mensagem, Mensagem.id == ultima.c.msg_id)
        .order_by(Conversa.atualizada_em.desc(), Conversa.id.desc())
    )
    if status is not None:
        stmt = stmt.where(Conversa.status == status)
    conversas = [
        {"conversa": c, "cliente": cli, "ultima": m} for c, cli, m in session.execute(stmt)
    ]
    return templates.TemplateResponse(
        request,
        "lista.html",
        {
            "conversas": conversas,
            "filtro": status.value if status else "todas",
            "contagens": _contagens(session),
            "negocio": configuracao.obter(session).negocio_nome,
        },
    )


def _conversa_ou_404(session: Session, conversa_id: int) -> Conversa:
    conversa = session.get(Conversa, conversa_id)
    if conversa is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")
    return conversa


@router.get("/conversas/{conversa_id}", response_class=HTMLResponse)
def detalhe(request: Request, conversa_id: int, session: SessionDep) -> HTMLResponse:
    conversa = _conversa_ou_404(session, conversa_id)
    mensagens = session.scalars(
        select(Mensagem).where(Mensagem.conversa_id == conversa_id).order_by(Mensagem.id)
    ).all()
    return templates.TemplateResponse(
        request,
        "conversa.html",
        {
            "conversa": conversa,
            "cliente": session.get(Cliente, conversa.cliente_id),
            "mensagens": mensagens,
            "negocio": configuracao.obter(session).negocio_nome,
        },
    )


@router.post("/conversas/{conversa_id}/devolver-bot")
def devolver_bot(conversa_id: int, session: SessionDep) -> RedirectResponse:
    conversa = _conversa_ou_404(session, conversa_id)
    if conversa.status == StatusConversa.humano:
        handoff.devolver_bot(conversa)
        session.commit()
    # 303: o navegador volta para a conversa com GET (padrão Post/Redirect/Get)
    return RedirectResponse(f"/painel/conversas/{conversa_id}", status.HTTP_303_SEE_OTHER)


# ---- Configurações (WhatsApp e dados do negócio) ----

_AVISOS = {"salvo": "Configurações salvas.", "ativado": "Recebimento ativado."}
_CAMPOS = (
    "negocio_nome",
    "atendente_telefone",
    "whatsapp_phone_number_id",
    "whatsapp_waba_id",
    "whatsapp_token",
    "whatsapp_app_secret",
)


async def _formulario(request: Request) -> dict[str, str]:
    """Lê application/x-www-form-urlencoded sem depender do python-multipart."""
    corpo = (await request.body()).decode("utf-8", "replace")
    return {k: v[-1] for k, v in parse_qs(corpo, keep_blank_values=True).items()}


def _pagina_config(
    request: Request,
    session: Session,
    *,
    ok: str | None = None,
    erro: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    cfg = configuracao.obter(session)
    base = settings.n8n_webhook_url
    return templates.TemplateResponse(
        request,
        "configuracoes.html",
        {
            "negocio": cfg.negocio_nome,
            "cfg": cfg,
            "mascara_token": configuracao.mascarar(cfg.whatsapp_token_cifrado),
            "mascara_secret": configuracao.mascarar(cfg.whatsapp_app_secret_cifrado),
            "webhook_url": base + ("" if base.endswith("/") else "/") + "webhook/whatsapp",
            "ok": ok,
            "erro": erro,
        },
        status_code=status_code,
    )


@router.get("/configuracoes", response_class=HTMLResponse)
def configuracoes(request: Request, session: SessionDep, msg: str | None = None) -> HTMLResponse:
    # só textos fixos: o valor de ?msg= nunca vai para o HTML
    return _pagina_config(request, session, ok=_AVISOS.get(msg or ""))


@router.post("/configuracoes", response_model=None)
def salvar_configuracoes(
    request: Request,
    session: SessionDep,
    form: Annotated[dict[str, str], Depends(_formulario)],
) -> HTMLResponse | RedirectResponse:
    try:
        configuracao.atualizar(
            session, configuracao.Alteracao(**{c: form.get(c) for c in _CAMPOS})
        )
    except ChaveAusente:
        return _pagina_config(
            request, session, erro="Defina CONFIG_CHAVE no .env e reinicie a API."
        )
    return RedirectResponse("/painel/configuracoes?msg=salvo", status.HTTP_303_SEE_OTHER)


HttpDep = Annotated[httpx.Client | None, Depends(get_whatsapp_http)]


@router.post("/configuracoes/testar", response_class=HTMLResponse)
def testar_conexao(request: Request, session: SessionDep, http: HttpDep) -> HTMLResponse:
    try:
        info = criar_whatsapp(configuracao.obter(session), http).consultar_numero()
    except WhatsAppError as e:
        return _pagina_config(request, session, erro=e.mensagem)
    return _pagina_config(request, session, ok=f"Conectado: {info['nome']} ({info['numero']})")


@router.post("/configuracoes/ativar", response_class=HTMLResponse)
def ativar_recebimento(request: Request, session: SessionDep, http: HttpDep) -> HTMLResponse:
    cfg = configuracao.obter(session)
    if not cfg.whatsapp_waba_id:
        return _pagina_config(request, session, erro="Informe o ID da conta (WABA) e salve.")
    try:
        criar_whatsapp(cfg, http).inscrever_app(cfg.whatsapp_waba_id)
    except WhatsAppError as e:
        return _pagina_config(request, session, erro=e.mensagem)
    return _pagina_config(request, session, ok=_AVISOS["ativado"])

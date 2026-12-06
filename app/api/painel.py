"""Painel web do atendente: lista de conversas, histórico e devolver para o bot.

As telas de Configurações ficam em `painel_config`; o layout (barra lateral) é comum."""
import secrets
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session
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
    prefix="/painel", tags=["painel"], dependencies=[Depends(autenticar), Depends(proteger_csrf)]
)
SessionDep = Annotated[Session, Depends(get_session)]


BARRA_MAX = 40  # conversas na barra lateral


def barra_lateral(session: Session) -> list[dict]:
    """Conversas mais recentes para a barra lateral (status e hora da última mensagem)."""
    stmt = (
        select(Conversa, Cliente)
        .join(Cliente, Cliente.id == Conversa.cliente_id)
        .order_by(Conversa.atualizada_em.desc(), Conversa.id.desc())
        .limit(BARRA_MAX)
    )
    return [{"conversa": c, "cliente": cli} for c, cli in session.execute(stmt)]


def contexto(session: Session, **extra) -> dict:
    """Dados comuns a todas as telas: nome do negócio e barra lateral."""
    return {
        "negocio": configuracao.obter(session).negocio_nome,
        "barra": barra_lateral(session),
        **extra,
    }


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
        contexto(
            session,
            conversas=conversas,
            filtro=status.value if status else "todas",
            contagens=_contagens(session),
        ),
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
        contexto(
            session,
            conversa=conversa,
            cliente=session.get(Cliente, conversa.cliente_id),
            mensagens=mensagens,
            ativa_id=conversa_id,
        ),
    )


@router.post("/conversas/{conversa_id}/devolver-bot")
def devolver_bot(conversa_id: int, session: SessionDep) -> RedirectResponse:
    conversa = _conversa_ou_404(session, conversa_id)
    if conversa.status == StatusConversa.humano:
        handoff.devolver_bot(conversa)
        session.commit()
    # 303: o navegador volta para a conversa com GET (padrão Post/Redirect/Get)
    return RedirectResponse(f"/painel/conversas/{conversa_id}", status.HTTP_303_SEE_OTHER)

"""Painel web do atendente: lista de conversas, histórico e devolver para o bot."""
import secrets
from pathlib import Path
from typing import Annotated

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

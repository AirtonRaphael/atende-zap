"""Login/logout do painel: sessão por JWT em cookie httponly."""
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.api.deps import get_usuario_atual
from app.core.config import settings
from app.core.jwt import TokenInvalido, decodificar, gerar_access_token, gerar_refresh_token
from app.db.session import get_session
from app.api.painel import versao_estatica
from app.models.usuario import RoleUsuario, Usuario
from app.services import usuarios

router = APIRouter(tags=["auth"])
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
templates.env.globals["versao_estatica"] = versao_estatica
SessionDep = Annotated[Session, Depends(get_session)]


async def _formulario(request: Request) -> dict[str, str]:
    """Lê application/x-www-form-urlencoded sem depender do python-multipart."""
    corpo = (await request.body()).decode("utf-8", "replace")
    return {k: v[-1] for k, v in parse_qs(corpo, keep_blank_values=True).items()}


Formulario = Annotated[dict[str, str], Depends(_formulario)]


def _set_cookies(resposta, access_token: str, refresh_token: str) -> None:
    resposta.set_cookie("access_token", access_token, httponly=True, samesite="lax",
                         secure=settings.jwt_cookie_secure, path="/")
    resposta.set_cookie("refresh_token", refresh_token, httponly=True, samesite="lax",
                         secure=settings.jwt_cookie_secure, path="/")


@router.get("/login")
def tela_login(request: Request, session: SessionDep):
    """Já logado? Manda pro painel certo em vez de mostrar o form de novo."""
    try:
        usuario = get_usuario_atual(session, request.cookies.get("access_token"))
    except HTTPException:
        return templates.TemplateResponse(request, "login.html", {"erro": None})
    destino = "/admin" if usuario.role == RoleUsuario.admin else "/painel"
    return RedirectResponse(destino, status_code=303)


@router.post("/login")
def login(request: Request, session: SessionDep, form: Formulario):
    email = (form.get("email") or "").strip().lower()
    senha = form.get("senha") or ""
    usuario = usuarios.autenticar(session, email, senha)
    if usuario is None:
        return templates.TemplateResponse(
            request, "login.html", {"erro": "E-mail ou senha inválidos."}, status_code=401
        )
    destino = "/admin" if usuario.role == RoleUsuario.admin else "/painel"
    resposta = RedirectResponse(destino, status_code=303)
    _set_cookies(resposta, gerar_access_token(usuario), gerar_refresh_token(usuario))
    return resposta


@router.post("/login/refresh")
def refresh(
    session: SessionDep, refresh_token: Annotated[str | None, Cookie()] = None
):
    if not refresh_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sem sessão")
    try:
        claims = decodificar(refresh_token)
    except TokenInvalido as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida") from exc
    if claims.get("type") != "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida")
    usuario = session.get(Usuario, int(claims["sub"]))
    if usuario is None or not usuario.ativo:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida")
    novo_access = gerar_access_token(usuario)
    resposta = HTMLResponse("{}", media_type="application/json")
    resposta.set_cookie("access_token", novo_access, httponly=True, samesite="lax",
                         secure=settings.jwt_cookie_secure, path="/")
    return resposta


@router.post("/logout")
def logout():
    resposta = RedirectResponse("/login", status_code=303)
    resposta.delete_cookie("access_token", path="/")
    resposta.delete_cookie("refresh_token", path="/")
    return resposta

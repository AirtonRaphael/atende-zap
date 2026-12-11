from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import (
    admin,
    agendamentos,
    auth,
    conversas,
    mensagens,
    painel,
    painel_config,
    termos,
    whatsapp,
)
from app.api.deps import TermosNaoAceitos, exigir_api_key, exigir_api_key_estrita, get_usuario_atual
from app.core.config import settings
from app.core.observabilidade import ID_VALIDO, configurar_logging, request_id
from app.db.session import get_session
from app.models.usuario import RoleUsuario

configurar_logging(settings.log_formato)

app = FastAPI(title="Atendente WhatsApp")


@app.middleware("http")
async def id_da_requisicao(request: Request, call_next):
    """Propaga X-Request-ID (ou gera um) para todo log da requisição e para a resposta."""
    recebido = request.headers.get("x-request-id", "")
    rid = recebido if ID_VALIDO.fullmatch(recebido) else uuid4().hex
    token = request_id.set(rid)
    try:
        resposta = await call_next(request)
    finally:
        request_id.reset(token)
    resposta.headers["X-Request-ID"] = rid
    return resposta


api_protegida = [Depends(exigir_api_key)]
app.include_router(mensagens.router, dependencies=api_protegida)
app.include_router(conversas.router, dependencies=api_protegida)
app.include_router(agendamentos.router, dependencies=api_protegida)
app.include_router(whatsapp.router, dependencies=[Depends(exigir_api_key_estrita)])
# o painel usa cookies JWT (login em /login)
app.include_router(auth.router)
app.include_router(termos.router)
app.include_router(painel.router)
app.include_router(painel_config.router)
app.include_router(painel_config.router_aprendizados)
app.include_router(admin.router)
app.mount(
    "/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static"
)


_PREFIXOS_COM_LOGIN = ("/painel", "/admin")
# Chamadas fetch() do painel.js (polling, envio de mensagem): esperam JSON/HTML parcial,
# nunca uma navegação de página inteira. Redirecionar essas pro /login injetaria a página de
# login inteira dentro de um <div> da UI (innerHTML) em vez de levar o usuário pra lá.
_SUFIXOS_AJAX = ("/barra", "/novas", "/mensagens")


def _e_rota_ajax(path: str) -> bool:
    return path == "/painel/barra" or path.endswith(_SUFIXOS_AJAX)


@app.exception_handler(StarletteHTTPException)
async def erro_401_redireciona_login(request: Request, exc: StarletteHTTPException):
    """Sem sessão em /painel ou /admin: manda para /login em vez de devolver JSON cru.

    As rotas de API (/mensagens, /conversas, /agendamentos, /whatsapp) usam X-API-Key, não
    cookie: continuam com o 401 JSON padrão, senão o n8n quebraria. As rotas AJAX do próprio
    painel (polling, envio de mensagem) também ficam de fora — ver `_e_rota_ajax`."""
    path = request.url.path
    if exc.status_code == 401 and path.startswith(_PREFIXOS_COM_LOGIN) and not _e_rota_ajax(path):
        return RedirectResponse(f"/login?next={path}", status_code=303)
    return await http_exception_handler(request, exc)


@app.exception_handler(TermosNaoAceitos)
async def termos_nao_aceitos(request: Request, exc: TermosNaoAceitos):
    """Assinante logado sem aceite dos Termos de Uso: manda pra tela de aceite antes do painel."""
    return RedirectResponse(f"/termos?next={request.url.path}", status_code=303)


def _destino_por_sessao(request: Request, session: Session) -> str | None:
    """`None` sem sessão válida; senão o painel certo pro papel do usuário logado."""
    try:
        usuario = get_usuario_atual(session, request.cookies.get("access_token"))
    except HTTPException:
        return None
    return "/admin" if usuario.role == RoleUsuario.admin else "/painel"


@app.get("/")
def raiz(request: Request, session: Annotated[Session, Depends(get_session)]) -> RedirectResponse:
    destino = _destino_por_sessao(request, session)
    return RedirectResponse(destino or "/login", status_code=303)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

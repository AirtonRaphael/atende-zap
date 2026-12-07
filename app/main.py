from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api import admin, agendamentos, auth, conversas, mensagens, painel, painel_config, termos, whatsapp
from app.api.deps import TermosNaoAceitos, exigir_api_key, exigir_api_key_estrita
from app.core.config import settings
from app.core.observabilidade import ID_VALIDO, configurar_logging, request_id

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


@app.exception_handler(TermosNaoAceitos)
async def termos_nao_aceitos(request: Request, exc: TermosNaoAceitos):
    """Assinante logado sem aceite dos Termos de Uso: manda pra tela de aceite antes do painel."""
    return RedirectResponse(f"/termos?next={request.url.path}", status_code=303)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

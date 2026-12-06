from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import agendamentos, conversas, mensagens, painel, painel_config, whatsapp
from app.api.deps import exigir_api_key, exigir_api_key_estrita

app = FastAPI(title="Atendente WhatsApp")
api_protegida = [Depends(exigir_api_key)]
app.include_router(mensagens.router, dependencies=api_protegida)
app.include_router(conversas.router, dependencies=api_protegida)
app.include_router(agendamentos.router, dependencies=api_protegida)
app.include_router(whatsapp.router, dependencies=[Depends(exigir_api_key_estrita)])
# o painel usa HTTP Basic próprio
app.include_router(painel.router)
app.include_router(painel_config.router)
app.include_router(painel_config.router_aprendizados)
app.mount(
    "/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static"
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

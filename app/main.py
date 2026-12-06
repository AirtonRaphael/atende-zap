from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import agendamentos, conversas, faq, mensagens, painel, whatsapp
from app.api.deps import exigir_api_key, exigir_api_key_estrita

app = FastAPI(title="Atendente WhatsApp")
api_protegida = [Depends(exigir_api_key)]
app.include_router(faq.router, dependencies=api_protegida)
app.include_router(mensagens.router, dependencies=api_protegida)
app.include_router(conversas.router, dependencies=api_protegida)
app.include_router(agendamentos.router, dependencies=api_protegida)
app.include_router(whatsapp.router, dependencies=[Depends(exigir_api_key_estrita)])
app.include_router(painel.router)  # painel usa HTTP Basic próprio
app.mount(
    "/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static"
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

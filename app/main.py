from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import agendamentos, conversas, faq, mensagens, painel

app = FastAPI(title="Atendente WhatsApp")
app.include_router(faq.router)
app.include_router(mensagens.router)
app.include_router(conversas.router)
app.include_router(painel.router)
app.include_router(agendamentos.router)
app.mount(
    "/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static"
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

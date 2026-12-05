from fastapi import FastAPI

from app.api import conversas, faq, mensagens

app = FastAPI(title="Atendente WhatsApp")
app.include_router(faq.router)
app.include_router(mensagens.router)
app.include_router(conversas.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

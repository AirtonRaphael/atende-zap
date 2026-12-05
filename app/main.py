from fastapi import FastAPI

from app.api import faq

app = FastAPI(title="Atendente WhatsApp")
app.include_router(faq.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

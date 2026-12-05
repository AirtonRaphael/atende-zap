from fastapi import FastAPI

app = FastAPI(title="Atendente WhatsApp")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

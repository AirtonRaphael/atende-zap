from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://atende:atende@localhost:5432/atende"

    llm_provider: str = "ollama"  # ollama | groq | fake
    llm_temperature: float = 0.2
    llm_max_tokens: int = 300
    llm_timeout: float = 30.0

    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"

    groq_api_key: str = ""
    groq_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "llama-3.1-8b-instant"

    # Painel (HTTP Basic). Sem senha configurada, o painel fica bloqueado.
    painel_usuario: str = "admin"
    painel_senha: str = ""
    negocio_nome: str = "Pizzaria Bella Massa"


settings = Settings()

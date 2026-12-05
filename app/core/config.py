from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://atende:atende@localhost:5432/atende"
    llm_provider: str = "ollama"  # ollama | groq | fake
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    groq_api_key: str = ""


settings = Settings()

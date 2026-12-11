from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://atende:atende@localhost:5432/atende"

    # "texto" (padrão) ou "json": uma linha JSON por evento, para agregadores de log
    log_formato: str = "texto"

    # Chave que o n8n manda em X-API-Key. Vazia = API aberta (só para dev local).
    api_token: str = ""

    # A IA é do assinante (provedor, modelo e chave em Painel > Configurações); aqui só limites.
    llm_temperature: float = 0.2
    # teto de saída generoso: em modelos de raciocínio ele inclui o "pensamento"
    llm_max_tokens: int = 2000
    # por chamada; o agente ainda tem prazo total (agente.PRAZO_TOTAL_SEG) e o n8n espera 60 s
    llm_timeout: float = 20.0
    # Organizador das informações do negócio: copia até 30.000 caracteres em JSON, então precisa
    # de mais saída e mais tempo que uma resposta de atendimento.
    organizador_max_tokens: int = 16000
    organizador_timeout: float = 180.0

    # Agenda: google | outlook | fake
    calendar_provider: str = "fake"
    agenda_fuso: str = "America/Sao_Paulo"
    # duração padrão quando quem agenda não informa uma
    agenda_duracao_min: int = 60
    # grade dos inícios possíveis, a partir da hora de abrir
    agenda_passo_min: int = 30
    agenda_max_dias: int = 60
    agenda_abre: str = "09:00"
    agenda_fecha: str = "18:00"
    agenda_dias: str = "0,1,2,3,4,5"  # segunda=0, como date.weekday()

    google_calendar_id: str = "primary"
    google_service_account_file: str = ""

    outlook_tenant_id: str = ""
    outlook_client_id: str = ""
    outlook_client_secret: str = ""
    outlook_usuario: str = ""  # e-mail da caixa cuja agenda recebe os eventos

    # Painel (login por e-mail/senha + JWT em cookie).
    painel_url: str = "http://localhost:8000"

    # Chave Fernet que cifra os segredos guardados na tabela de configuração.
    config_chave: str = ""

    # Secret HS256 dos JWT de sessão (login do painel/admin). Distinto de config_chave:
    # aquela cifra segredos (Fernet), esta assina tokens (HMAC).
    jwt_chave: str = ""
    jwt_cookie_secure: bool = True

    # Endereço público do n8n; o webhook da Meta fica em {N8N_WEBHOOK_URL}webhook/whatsapp.
    n8n_webhook_url: str = "http://localhost:5678/"

    # Dias de trial a partir da criação do tenant (admin > Tenants).
    trial_dias: int = 7

    @field_validator("llm_timeout")
    @classmethod
    def _faixa_do_timeout(cls, valor: float) -> float:
        # cada rodada precisa caber nos 45 s do agente: acima de 30 s nenhuma rodada começaria
        if not 5 <= valor <= 30:
            raise ValueError("LLM_TIMEOUT deve ficar entre 5 e 30 segundos")
        return valor

    @field_validator("agenda_duracao_min", "agenda_passo_min")
    @classmethod
    def _faixa_da_agenda(cls, valor: int, info) -> int:
        minimo = 15 if info.field_name == "agenda_duracao_min" else 5
        if not minimo <= valor <= 480:
            # cita a variável do .env, que é o que o operador precisa corrigir
            raise ValueError(
                f"{info.field_name.upper()} deve ficar entre {minimo} e 480 minutos"
            )
        return valor


settings = Settings()

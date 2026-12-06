from app.core.config import settings
from app.llm.anthropic import AnthropicLLM
from app.llm.base import (
    LLM,
    ChamadaFerramenta,
    Consumo,
    IaNaoConfiguradaError,
    LLMError,
    Mensagens,
    Provedor,
    RespostaLLM,
)
from app.llm.fake import FakeLLM
from app.llm.http import URLS_OPENAI_COMPATIVEL, GroqLLM, OpenAICompativelLLM
from app.llm.indisponivel import IaNaoConfigurada


def criar_llm_provedor(provedor: Provedor, api_key: str, modelo: str) -> LLM:
    """Adapter do provedor escolhido pelo assinante (chave própria)."""
    if not api_key or not modelo:
        raise IaNaoConfiguradaError()
    if provedor == Provedor.anthropic:
        return AnthropicLLM(api_key, modelo)
    url = URLS_OPENAI_COMPATIVEL[provedor]
    cfg = settings
    return OpenAICompativelLLM(
        provedor.value, api_key, modelo, url,
        cfg.llm_temperature, cfg.llm_max_tokens, cfg.llm_timeout,
    )


__all__ = [
    "LLM", "AnthropicLLM", "ChamadaFerramenta", "Consumo", "OpenAICompativelLLM", "Provedor",
    "criar_llm_provedor", "FakeLLM", "GroqLLM", "IaNaoConfigurada", "IaNaoConfiguradaError",
    "LLMError", "Mensagens", "RespostaLLM",
]

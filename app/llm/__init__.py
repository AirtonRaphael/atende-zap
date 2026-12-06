from app.core.config import Settings, settings
from app.llm.anthropic import AnthropicLLM
from app.llm.base import (
    LLM,
    ChamadaFerramenta,
    Consumo,
    LLMError,
    Mensagens,
    Provedor,
    RespostaLLM,
)
from app.llm.fake import FakeLLM
from app.llm.fallback import FallbackLLM
from app.llm.http import URLS_OPENAI_COMPATIVEL, GroqLLM, OllamaLLM, OpenAICompativelLLM


def _ollama(cfg: Settings) -> OllamaLLM:
    return OllamaLLM(
        cfg.ollama_url, cfg.ollama_model, cfg.llm_temperature, cfg.llm_max_tokens, cfg.llm_timeout
    )


def _groq(cfg: Settings) -> GroqLLM:
    return GroqLLM(
        cfg.groq_api_key, cfg.groq_model, cfg.groq_url,
        cfg.llm_temperature, cfg.llm_max_tokens, cfg.llm_timeout,
    )


def criar_llm(cfg: Settings = settings) -> LLM:
    """ollama: Ollama com fallback para Groq se houver chave. groq: só Groq. fake: testes."""
    match cfg.llm_provider:
        case "fake":
            return FakeLLM()
        case "groq":
            return _groq(cfg)
        case "ollama":
            if cfg.groq_api_key:
                return FallbackLLM([_ollama(cfg), _groq(cfg)])
            return _ollama(cfg)
    raise ValueError(f"LLM_PROVIDER inválido: {cfg.llm_provider!r}")


def criar_llm_provedor(provedor: Provedor, api_key: str, modelo: str) -> LLM:
    """Adapter do provedor escolhido pelo assinante (chave própria)."""
    if not api_key or not modelo:
        raise LLMError("IA não configurada")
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
    "criar_llm_provedor", "FakeLLM", "FallbackLLM", "GroqLLM", "LLMError", "Mensagens",
    "OllamaLLM", "RespostaLLM", "criar_llm",
]

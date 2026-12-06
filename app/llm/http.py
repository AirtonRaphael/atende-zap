"""Adapters HTTP: Ollama (local) e provedores com API compatível com OpenAI."""
import json
from typing import Any

import httpx

from app.llm.base import ChamadaFerramenta, Consumo, LLMError, Mensagens, Provedor, RespostaLLM


def _post(client: httpx.Client, url: str, payload: dict, provedor: str) -> dict:
    try:
        r = client.post(url, json=payload)
        r.raise_for_status()
        return r.json()
    except httpx.TimeoutException as e:
        raise LLMError(f"{provedor}: timeout") from e
    except httpx.HTTPStatusError as e:
        raise LLMError(f"{provedor}: HTTP {e.response.status_code}") from e
    except (httpx.HTTPError, ValueError) as e:
        raise LLMError(f"{provedor}: {type(e).__name__}") from e


def _texto(conteudo: object, provedor: str) -> str:
    if not isinstance(conteudo, str) or not conteudo.strip():
        raise LLMError(f"{provedor}: resposta vazia")
    return conteudo.strip()


URLS_OPENAI_COMPATIVEL = {
    Provedor.openai: "https://api.openai.com/v1",
    Provedor.gemini: "https://generativelanguage.googleapis.com/v1beta/openai",
    Provedor.groq: "https://api.groq.com/openai/v1",
}


def _int(valor: object) -> int:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


def _consumo(usage: object) -> Consumo:
    """Lê `usage` no formato OpenAI; ausente ou malformado vira consumo zero."""
    if not isinstance(usage, dict):
        return Consumo()
    detalhes = usage.get("prompt_tokens_details")
    cache = _int(detalhes.get("cached_tokens")) if isinstance(detalhes, dict) else 0
    entrada = max(_int(usage.get("prompt_tokens")) - cache, 0)
    return Consumo(entrada, _int(usage.get("completion_tokens")), cache)


def _resposta(mensagem: object, provedor: str, consumo: Consumo | None = None) -> RespostaLLM:
    """Converte a mensagem 'assistant' (formato OpenAI/Ollama) em RespostaLLM, sem alterá-la."""
    if not isinstance(mensagem, dict):
        raise LLMError(f"{provedor}: formato inesperado")
    chamadas: list[ChamadaFerramenta] = []
    try:
        for i, tc in enumerate(mensagem.get("tool_calls") or []):
            fn = tc["function"]
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args or "{}")
            if not isinstance(args, dict):
                raise TypeError("argumentos")
            chamadas.append(ChamadaFerramenta(str(tc.get("id") or f"call_{i}"), fn["name"], args))
    except (KeyError, TypeError, AttributeError, ValueError) as e:
        raise LLMError(f"{provedor}: formato inesperado") from e
    conteudo = mensagem.get("content")
    texto = conteudo.strip() if isinstance(conteudo, str) and conteudo.strip() else None
    if texto is None and not chamadas:
        raise LLMError(f"{provedor}: resposta vazia")
    return RespostaLLM(texto, chamadas, mensagem, consumo or Consumo())


class OllamaLLM:
    nome = "ollama"

    def __init__(
        self,
        url: str,
        modelo: str,
        temperatura: float = 0.2,
        max_tokens: int = 300,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.modelo = modelo
        self.temperatura = temperatura
        self.max_tokens = max_tokens
        self._client = client or httpx.Client(base_url=url, timeout=timeout)

    def _payload(self, mensagens: Mensagens) -> dict:
        return {
            "model": self.modelo,
            "messages": mensagens,
            "stream": False,
            "options": {"temperature": self.temperatura, "num_predict": self.max_tokens},
        }

    def conversar(self, mensagens: Mensagens, ferramentas: list[dict[str, Any]]) -> RespostaLLM:
        dados = _post(
            self._client,
            "/api/chat",
            {**self._payload(mensagens), "tools": ferramentas},
            self.nome,
        )
        try:
            mensagem = dados["message"]
        except (KeyError, TypeError) as e:
            raise LLMError("ollama: formato inesperado") from e
        return _resposta(mensagem, self.nome)

    def responder(self, mensagens: Mensagens) -> str:
        dados = _post(self._client, "/api/chat", self._payload(mensagens), self.nome)
        try:
            conteudo = dados["message"]["content"]
        except (KeyError, TypeError) as e:
            raise LLMError("ollama: formato inesperado") from e
        return _texto(conteudo, self.nome)


class OpenAICompativelLLM:
    """Provedores com API /chat/completions no formato OpenAI (OpenAI, Gemini, Groq)."""

    def __init__(
        self,
        nome: str,
        api_key: str,
        modelo: str,
        url: str,
        temperatura: float = 0.2,
        max_tokens: int = 300,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.nome = nome
        self.modelo = modelo
        self.temperatura = temperatura
        self.max_tokens = max_tokens
        self._client = client or httpx.Client(
            base_url=url, timeout=timeout, headers={"Authorization": f"Bearer {api_key}"}
        )

    def _payload(self, mensagens: Mensagens) -> dict:
        return {
            "model": self.modelo,
            "messages": mensagens,
            "temperature": self.temperatura,
            "max_tokens": self.max_tokens,
        }

    def conversar(self, mensagens: Mensagens, ferramentas: list[dict[str, Any]]) -> RespostaLLM:
        dados = _post(
            self._client,
            "/chat/completions",
            {**self._payload(mensagens), "tools": ferramentas},
            self.nome,
        )
        try:
            mensagem = dados["choices"][0]["message"]
            usage = dados.get("usage")
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise LLMError(f"{self.nome}: formato inesperado") from e
        return _resposta(mensagem, self.nome, _consumo(usage))

    def responder(self, mensagens: Mensagens) -> str:
        dados = _post(self._client, "/chat/completions", self._payload(mensagens), self.nome)
        try:
            conteudo = dados["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"{self.nome}: formato inesperado") from e
        return _texto(conteudo, self.nome)


class GroqLLM(OpenAICompativelLLM):
    def __init__(
        self,
        api_key: str,
        modelo: str,
        url: str = URLS_OPENAI_COMPATIVEL[Provedor.groq],
        temperatura: float = 0.2,
        max_tokens: int = 300,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise LLMError("groq: GROQ_API_KEY não configurada")
        super().__init__("groq", api_key, modelo, url, temperatura, max_tokens, timeout, client)

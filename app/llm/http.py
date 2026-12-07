"""Adapter HTTP dos provedores com API compatível com OpenAI."""
import json
from typing import Any

import httpx

from app.llm.base import ChamadaFerramenta, Consumo, LLMError, Mensagens, Provedor, RespostaLLM


class EsforcoRecusado(LLMError):
    """O modelo não aceita `reasoning_effort` (modelos sem raciocínio respondem 400)."""


def _motivo_400(resposta: httpx.Response) -> str:
    """Classifica o 400 sem repassar o texto do provedor: "esforco", "chave" ou ""."""
    corpo = resposta.text.lower()
    if "reasoning_effort" in corpo or "reasoning effort" in corpo:
        return "esforco"
    if "api_key_invalid" in corpo or "api key not valid" in corpo:
        return "chave"
    return ""


def _post(
    client: httpx.Client, url: str, payload: dict, provedor: str, timeout: float | None = None
) -> dict:
    try:
        r = client.post(url, json=payload) if timeout is None else client.post(
            url, json=payload, timeout=timeout
        )
        r.raise_for_status()
        return r.json()
    except httpx.TimeoutException as e:
        raise LLMError(f"{provedor}: timeout") from e
    except httpx.HTTPStatusError as e:
        status = e.response.status_code
        motivo = _motivo_400(e.response) if status == 400 else ""
        if motivo == "esforco" and "reasoning_effort" in payload:
            raise EsforcoRecusado(f"{provedor}: HTTP 400") from e
        sufixo = " chave" if motivo == "chave" else ""
        raise LLMError(f"{provedor}: HTTP {status}{sufixo}") from e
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
    """Converte a mensagem 'assistant' (formato OpenAI) em RespostaLLM, sem alterá-la."""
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


class OpenAICompativelLLM:
    """Provedores com API /chat/completions no formato OpenAI (OpenAI, Gemini, Groq)."""

    def __init__(
        self,
        nome: str,
        api_key: str,
        modelo: str,
        url: str,
        temperatura: float = 0.2,
        max_tokens: int = 2000,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.nome = nome
        self.modelo = modelo
        self.temperatura = temperatura
        self.max_tokens = max_tokens
        # vira True quando o modelo recusa reasoning_effort (gpt-4o, gemini 2.0...)
        self._sem_esforco = False
        # vira True quando o provedor/modelo recusa response_format (modo JSON)
        self._sem_json = False
        self._client = client or httpx.Client(
            base_url=url, timeout=timeout, headers={"Authorization": f"Bearer {api_key}"}
        )

    def _payload(self, mensagens: Mensagens) -> dict:
        # o teto de saída inclui o raciocínio: com pouco, o modelo não chega a responder
        if self.nome == Provedor.openai:
            # modelos de raciocínio da OpenAI rejeitam max_tokens e temperature
            return {
                "model": self.modelo,
                "messages": mensagens,
                "max_completion_tokens": self.max_tokens,
                **({} if self._sem_esforco else {"reasoning_effort": "low"}),
            }
        payload = {
            "model": self.modelo,
            "messages": mensagens,
            "temperature": self.temperatura,
            "max_tokens": self.max_tokens,
        }
        if self.nome == Provedor.gemini and not self._sem_esforco:
            payload["reasoning_effort"] = "low"
        return payload

    def _enviar(self, montar, timeout: float | None = None) -> dict:
        """POST /chat/completions; se o modelo recusar reasoning_effort, refaz uma vez sem ele."""
        try:
            return _post(self._client, "/chat/completions", montar(), self.nome, timeout)
        except EsforcoRecusado:
            self._sem_esforco = True
            return _post(self._client, "/chat/completions", montar(), self.nome, timeout)

    def conversar(
        self,
        mensagens: Mensagens,
        ferramentas: list[dict[str, Any]],
        so_texto: bool = False,
        limite_seg: float | None = None,
        formato_json: bool = False,
    ) -> RespostaLLM:
        def montar() -> dict:
            payload = self._payload(mensagens)
            if ferramentas:  # lista vazia é recusada por alguns provedores
                payload = {**payload, "tools": ferramentas}
                if so_texto:
                    payload["tool_choice"] = "none"
            if formato_json and not self._sem_json:
                payload["response_format"] = {"type": "json_object"}
            return payload

        try:
            dados = self._enviar(montar, limite_seg)
        except LLMError as e:
            if not (formato_json and not self._sem_json and "HTTP 400" in str(e)):
                raise
            self._sem_json = True  # o modelo não aceita modo JSON: refaz sem ele e lembra
            dados = self._enviar(montar, limite_seg)
        try:
            mensagem = dados["choices"][0]["message"]
            usage = dados.get("usage")
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise LLMError(f"{self.nome}: formato inesperado") from e
        return _resposta(mensagem, self.nome, _consumo(usage))

    def responder(self, mensagens: Mensagens) -> str:
        dados = self._enviar(lambda: self._payload(mensagens))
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
        max_tokens: int = 2000,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise LLMError("groq: GROQ_API_KEY não configurada")
        super().__init__("groq", api_key, modelo, url, temperatura, max_tokens, timeout, client)

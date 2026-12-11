"""Adapter da Anthropic via SDK oficial (conversão do histórico no formato OpenAI)."""
import json
from typing import Any

import anthropic

from app.core.config import settings
from app.llm.base import ChamadaFerramenta, Consumo, LLMError, Mensagens, RespostaLLM

_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_PREFIXOS_FALLBACK = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-")


def _suporta_fallback(modelo: str) -> bool:
    return modelo.startswith(_PREFIXOS_FALLBACK)


def _texto(conteudo: Any) -> str:
    return conteudo if isinstance(conteudo, str) else json.dumps(conteudo, ensure_ascii=False)


def _blocos_assistant(m: dict[str, Any]) -> list[dict[str, Any]]:
    """Mensagem assistant no formato OpenAI (sem blocos brutos) -> blocos text/tool_use."""
    blocos: list[dict[str, Any]] = []
    conteudo = m.get("content")
    if isinstance(conteudo, str) and conteudo.strip():
        blocos.append({"type": "text", "text": conteudo})
    for tc in m.get("tool_calls") or []:
        fn = tc.get("function") or {}
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                args = {}
        blocos.append(
            {
                "type": "tool_use",
                "id": tc.get("id"),
                "name": fn.get("name"),
                "input": args if isinstance(args, dict) else {},
            }
        )
    return blocos


def _converter(mensagens: Mensagens) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Histórico OpenAI -> (blocos `system`, mensagens Anthropic)."""
    system: list[dict[str, Any]] = []
    saida: list[dict[str, Any]] = []
    resultados: list[dict[str, Any]] = []  # tool_results pendentes (viram uma só mensagem user)

    def descarregar() -> None:
        if resultados:
            saida.append({"role": "user", "content": list(resultados)})
            resultados.clear()

    for m in mensagens:
        papel = m.get("role")
        if papel == "tool":
            resultados.append(
                {
                    "type": "tool_result",
                    "tool_use_id": m.get("tool_call_id"),
                    "content": _texto(m.get("content")),
                }
            )
            continue
        descarregar()
        if papel == "system":
            bloco: dict[str, Any] = {"type": "text", "text": _texto(m.get("content"))}
            if not system:
                bloco["cache_control"] = {"type": "ephemeral"}
            system.append(bloco)
        elif papel == "user":
            texto = _texto(m.get("content") or "")
            if texto.strip():
                saida.append({"role": "user", "content": texto})
        elif papel == "assistant":
            if m.get("_anthropic"):
                saida.append({"role": "assistant", "content": m["_anthropic"]})
                continue
            blocos = _blocos_assistant(m)
            if len(blocos) == 1 and blocos[0]["type"] == "text":
                saida.append({"role": "assistant", "content": blocos[0]["text"]})
            elif blocos:
                saida.append({"role": "assistant", "content": blocos})
    descarregar()
    # a Anthropic exige que a conversa comece pelo cliente: descarta o que vier antes
    # (resposta antiga cortada pela janela do histórico, tool_result órfão)
    while saida and not (saida[0]["role"] == "user" and isinstance(saida[0]["content"], str)):
        saida.pop(0)
    return system, saida


def _ferramentas(ferramentas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for f in ferramentas:
        fn = f["function"]
        out.append(
            {
                "name": fn["name"],
                "description": fn.get("description", ""),
                "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
            }
        )
    return out


class AnthropicLLM:
    nome = "anthropic"

    def __init__(
        self,
        api_key: str,
        modelo: str,
        max_tokens: int = 4000,
        client: anthropic.Anthropic | None = None,
        timeout: float | None = None,
    ) -> None:
        if not api_key and client is None:
            raise LLMError("anthropic: chave não configurada")
        self.modelo = modelo
        self.max_tokens = max_tokens
        self._client = client or anthropic.Anthropic(
            api_key=api_key, timeout=timeout or settings.llm_timeout, max_retries=1
        )

    def _chamar(
        self,
        mensagens: Mensagens,
        ferramentas: list[dict[str, Any]] | None,
        so_texto: bool = False,
        limite_seg: float | None = None,
    ):
        system, msgs = _converter(mensagens)
        kwargs: dict[str, Any] = {
            "model": self.modelo,
            "max_tokens": self.max_tokens,
            "messages": msgs,
            "output_config": {"effort": "low"},
        }
        if system:
            kwargs["system"] = system
        if ferramentas:
            kwargs["tools"] = _ferramentas(ferramentas)
            if so_texto:
                kwargs["tool_choice"] = {"type": "none"}
        # chamada com limite próprio: prazo menor e sem retentativa (que dobraria o tempo)
        cliente = (
            self._client if limite_seg is None
            else self._client.with_options(timeout=limite_seg, max_retries=0)
        )
        try:
            if _suporta_fallback(self.modelo):
                return cliente.beta.messages.create(
                    betas=[_FALLBACK_BETA], fallbacks="default", **kwargs
                )
            return cliente.messages.create(**kwargs)
        except anthropic.APIStatusError as e:
            raise LLMError(f"anthropic: HTTP {e.status_code}") from e
        except anthropic.APITimeoutError as e:
            raise LLMError("anthropic: timeout") from e
        except anthropic.APIError as e:
            raise LLMError(f"anthropic: {type(e).__name__}") from e

    def conversar(
        self,
        mensagens: Mensagens,
        ferramentas: list[dict[str, Any]],
        so_texto: bool = False,
        limite_seg: float | None = None,
        formato_json: bool = False,  # sem modo JSON na Anthropic: o prompt basta
    ) -> RespostaLLM:
        resp = self._chamar(mensagens, ferramentas, so_texto, limite_seg)
        if resp.stop_reason == "refusal":
            raise LLMError("anthropic: recusa")
        blocos = [b.model_dump(mode="json", exclude_none=True) for b in resp.content]
        textos = [b["text"] for b in blocos if b.get("type") == "text" and b.get("text")]
        texto = "\n".join(t.strip() for t in textos).strip() or None
        chamadas = [
            ChamadaFerramenta(b["id"], b["name"], b.get("input") or {})
            for b in blocos
            if b.get("type") == "tool_use"
        ]
        if texto is None and not chamadas:
            raise LLMError("anthropic: resposta vazia")
        mensagem = {
            "role": "assistant",
            "content": texto,
            "tool_calls": [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {
                        "name": c.nome,
                        "arguments": json.dumps(c.argumentos, ensure_ascii=False),
                    },
                }
                for c in chamadas
            ],
            "_anthropic": blocos,
        }
        u = resp.usage
        # input_tokens exclui escrita de cache, que é cobrada: soma na entrada.
        entrada = (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
        consumo = Consumo(
            entrada, u.output_tokens or 0, getattr(u, "cache_read_input_tokens", 0) or 0
        )
        return RespostaLLM(texto, chamadas, mensagem, consumo)

    def responder(self, mensagens: Mensagens) -> str:
        r = self.conversar(mensagens, [])
        if r.texto is None:
            raise LLMError("anthropic: resposta vazia")
        return r.texto

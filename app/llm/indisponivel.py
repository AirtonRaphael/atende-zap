from typing import Any

from app.llm.base import LLMError, Mensagens, RespostaLLM


class IaNaoConfigurada:
    """LLM usado quando o assinante ainda não cadastrou provedor, modelo e chave."""

    nome = "nenhum"

    def responder(self, mensagens: Mensagens) -> str:
        raise LLMError("IA não configurada")

    def conversar(self, mensagens: Mensagens, ferramentas: list[dict[str, Any]]) -> RespostaLLM:
        raise LLMError("IA não configurada")

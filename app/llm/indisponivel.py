from typing import Any

from app.llm.base import IaNaoConfiguradaError, Mensagens, RespostaLLM


class IaNaoConfigurada:
    """LLM usado quando o assinante ainda não cadastrou provedor, modelo e chave."""

    nome = "nenhum"

    def responder(self, mensagens: Mensagens) -> str:
        raise IaNaoConfiguradaError()

    def conversar(
        self,
        mensagens: Mensagens,
        ferramentas: list[dict[str, Any]],
        so_texto: bool = False,
        limite_seg: float | None = None,
        formato_json: bool = False,
    ) -> RespostaLLM:
        raise IaNaoConfiguradaError()

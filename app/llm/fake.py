from collections.abc import Iterable
from typing import Any

from app.llm.base import ChamadaFerramenta, LLMError, Mensagens, RespostaLLM


class FakeLLM:
    """LLM de teste: devolve respostas programadas e guarda as chamadas.

    Itens da fila: `str`, `RespostaLLM` ou exceção (levantada em vez de devolvida).
    `chamadas` guarda uma cópia rasa das mensagens de cada chamada.
    """

    nome = "fake"

    def __init__(
        self, respostas: Iterable[str | RespostaLLM | Exception] = (), padrao: str = "ok"
    ) -> None:
        self._fila = list(respostas)
        self.padrao = padrao
        self.chamadas: list[Mensagens] = []
        self.ferramentas_vistas: list[list[dict[str, Any]]] = []
        self.so_texto_vistos: list[bool] = []
        self.limites_vistos: list[float | None] = []
        self.json_vistos: list[bool] = []

    def _proximo(self) -> str | RespostaLLM:
        item = self._fila.pop(0) if self._fila else self.padrao
        if isinstance(item, Exception):
            raise item
        return item

    def responder(self, mensagens: Mensagens) -> str:
        self.chamadas.append(list(mensagens))
        item = self._proximo()
        return item if isinstance(item, str) else (item.texto or "")

    def conversar(
        self,
        mensagens: Mensagens,
        ferramentas: list[dict[str, Any]],
        so_texto: bool = False,
        limite_seg: float | None = None,
        formato_json: bool = False,
    ) -> RespostaLLM:
        self.chamadas.append(list(mensagens))
        self.ferramentas_vistas.append(ferramentas)
        self.so_texto_vistos.append(so_texto)
        self.limites_vistos.append(limite_seg)
        self.json_vistos.append(formato_json)
        item = self._proximo()
        if isinstance(item, str):
            return RespostaLLM(item, [], {"role": "assistant", "content": item})
        return item


__all__ = ["ChamadaFerramenta", "FakeLLM", "LLMError", "RespostaLLM"]

from collections.abc import Iterable

from app.llm.base import LLMError, Mensagens


class FakeLLM:
    """LLM de teste: devolve respostas programadas e guarda as chamadas.

    Um item `LLMError` (ou outra exceção) na fila é levantado em vez de devolvido.
    """

    nome = "fake"

    def __init__(self, respostas: Iterable[str | Exception] = (), padrao: str = "ok") -> None:
        self._fila = list(respostas)
        self.padrao = padrao
        self.chamadas: list[Mensagens] = []

    def responder(self, mensagens: Mensagens) -> str:
        self.chamadas.append(mensagens)
        item = self._fila.pop(0) if self._fila else self.padrao
        if isinstance(item, Exception):
            raise item
        return item


__all__ = ["FakeLLM", "LLMError"]

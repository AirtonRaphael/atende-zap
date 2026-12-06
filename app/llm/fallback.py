import logging
from typing import Any

from app.llm.base import LLM, LLMError, Mensagens, RespostaLLM

log = logging.getLogger(__name__)


class FallbackLLM:
    """Tenta cada provedor em ordem; levanta LLMError só se todos falharem."""

    def __init__(self, provedores: list[LLM]) -> None:
        if not provedores:
            raise ValueError("FallbackLLM precisa de pelo menos um provedor")
        self.provedores = provedores
        self.nome = "+".join(p.nome for p in provedores)

    def responder(self, mensagens: Mensagens) -> str:
        erros: list[str] = []
        for p in self.provedores:
            try:
                return p.responder(mensagens)
            except LLMError as e:
                log.warning("LLM %s falhou: %s", p.nome, e)  # sem texto do cliente (LGPD)
                erros.append(str(e))
        raise LLMError("; ".join(erros))

    def conversar(self, mensagens: Mensagens, ferramentas: list[dict[str, Any]]) -> RespostaLLM:
        erros: list[str] = []
        for p in self.provedores:
            try:
                return p.conversar(mensagens, ferramentas)
            except LLMError as e:
                log.warning("LLM %s falhou: %s", p.nome, e)  # sem texto do cliente (LGPD)
                erros.append(str(e))
        raise LLMError("; ".join(erros))

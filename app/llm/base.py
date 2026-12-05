from typing import Protocol

Mensagens = list[dict[str, str]]


class LLMError(Exception):
    """Falha ao obter resposta do provedor (rede, timeout, HTTP, formato)."""


class LLM(Protocol):
    nome: str

    def responder(self, mensagens: Mensagens) -> str:
        """Recebe mensagens no formato chat (system/user/assistant) e devolve o texto."""
        ...

from dataclasses import dataclass
from typing import Any, Protocol

Mensagens = list[dict[str, Any]]


class LLMError(Exception):
    """Falha ao obter resposta do provedor (rede, timeout, HTTP, formato)."""


@dataclass(frozen=True)
class ChamadaFerramenta:
    id: str
    nome: str
    argumentos: dict[str, Any]


@dataclass(frozen=True)
class RespostaLLM:
    texto: str | None  # None quando só há chamadas
    chamadas: list[ChamadaFerramenta]
    mensagem: dict[str, Any]  # mensagem "assistant" como veio (reenviar no histórico)


class LLM(Protocol):
    nome: str

    def responder(self, mensagens: Mensagens) -> str:
        """Recebe mensagens no formato chat (system/user/assistant) e devolve o texto."""
        ...

    def conversar(self, mensagens: Mensagens, ferramentas: list[dict[str, Any]]) -> RespostaLLM:
        """Como `responder`, mas o modelo pode pedir chamadas de ferramentas."""
        ...

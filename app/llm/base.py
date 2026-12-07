from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

Mensagens = list[dict[str, Any]]


class LLMError(Exception):
    """Falha ao obter resposta do provedor (rede, timeout, HTTP, formato)."""


class IaNaoConfiguradaError(LLMError):
    """O assinante ainda não cadastrou provedor, modelo e chave de IA."""

    def __init__(self, mensagem: str = "IA não configurada") -> None:
        super().__init__(mensagem)


@dataclass(frozen=True)
class ChamadaFerramenta:
    id: str
    nome: str
    argumentos: dict[str, Any]


class Provedor(StrEnum):
    openai = "openai"
    anthropic = "anthropic"
    gemini = "gemini"
    groq = "groq"


@dataclass(frozen=True)
class Consumo:
    entrada: int = 0  # tokens de entrada cobrados (inclui escrita de cache; sem os lidos do cache)
    saida: int = 0
    cache: int = 0  # tokens de entrada lidos do cache


@dataclass(frozen=True)
class RespostaLLM:
    texto: str | None  # None quando só há chamadas
    chamadas: list[ChamadaFerramenta]
    mensagem: dict[str, Any]  # mensagem "assistant" como veio (reenviar no histórico)
    consumo: Consumo = Consumo()


class LLM(Protocol):
    nome: str

    def responder(self, mensagens: Mensagens) -> str:
        """Recebe mensagens no formato chat (system/user/assistant) e devolve o texto."""
        ...

    def conversar(
        self,
        mensagens: Mensagens,
        ferramentas: list[dict[str, Any]],
        so_texto: bool = False,
        limite_seg: float | None = None,
        formato_json: bool = False,
    ) -> RespostaLLM:
        """Como `responder`, mas o modelo pode pedir chamadas de ferramentas.

        `so_texto=True` obriga resposta em texto (tool_choice "none"). As definições das
        ferramentas continuam indo: o histórico pode ter chamadas e a Anthropic recusa
        tool_use/tool_result sem `tools`.

        `limite_seg` troca o timeout desta chamada (e, na Anthropic, desliga a retentativa);
        `formato_json=True` pede saída JSON onde o provedor tem esse modo (os demais ignoram).
        """
        ...

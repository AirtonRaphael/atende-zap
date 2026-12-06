"""Regra de transferência para humano.

Transfere quando:
1. o cliente usa uma palavra-chave ("atendente", "humano"...);
2. o cliente pede explicitamente ("quero falar com uma pessoa");
3. o bot falha duas vezes seguidas (erro do LLM ou laço de ferramentas sem fim).

O agente também transfere (ferramenta, IA não configurada, limite por hora).
"""
import re

from app.models import Conversa
from app.models.conversa import StatusConversa
from app.services.faq import normalizar

LIMITE_FALHAS = 2

PALAVRAS_CHAVE = frozenset({"atendente", "humano", "humana", "operador", "operadora", "gerente"})

# Pedido explícito: "falar com alguém/uma pessoa/gente de verdade", "me liga", etc.
PEDIDO_EXPLICITO = re.compile(
    r"\b(falar|conversar|atendimento)\s+com\s+(alguem|uma pessoa|pessoa|gente|um ser humano)\b"
    r"|\bpessoa de verdade\b"
    r"|\bnao (quero|gosto de) (falar com )?(robo|bot|maquina)\b"
)

TEXTO_TRANSFERENCIA = (
    "Certo! Vou te passar para um atendente. Em instantes alguém responde por aqui."
)
TEXTO_TRANSFERENCIA_FALHAS = (
    "Não consegui te ajudar com isso. Vou chamar um atendente, "
    "em instantes alguém responde por aqui."
)


def pediu_humano(texto: str) -> bool:
    norm = normalizar(texto)
    palavras = set(re.findall(r"[a-z]+", norm))
    return bool(palavras & PALAVRAS_CHAVE) or bool(PEDIDO_EXPLICITO.search(norm))


def registrar_resultado(conversa: Conversa, falhou: bool) -> bool:
    """Atualiza o contador e diz se atingiu o limite de falhas seguidas."""
    conversa.falhas_seguidas = (conversa.falhas_seguidas or 0) + 1 if falhou else 0
    return conversa.falhas_seguidas >= LIMITE_FALHAS


def transferir(conversa: Conversa) -> None:
    conversa.status = StatusConversa.humano
    conversa.falhas_seguidas = 0


def devolver_bot(conversa: Conversa) -> None:
    conversa.status = StatusConversa.bot
    conversa.falhas_seguidas = 0

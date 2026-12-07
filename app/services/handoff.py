"""Regra de transferência para humano.

Transfere quando:
1. o cliente usa uma palavra-chave ("atendente", "humano"...);
2. o cliente pede explicitamente ("quero falar com uma pessoa");
3. o bot falha duas vezes seguidas (erro do LLM ou laço de ferramentas sem fim).

O agente também transfere (ferramenta, IA não configurada, limite por hora).
"""
import enum
import logging
import re
from datetime import UTC, datetime

from app.models import Conversa
from app.models.conversa import StatusConversa
from app.services.conhecimento import normalizar

log = logging.getLogger(__name__)

LIMITE_FALHAS = 2


class MotivoTransferencia(str, enum.Enum):
    """Por que a conversa foi para humano. Valor fixo: nunca texto do cliente nem da resposta."""

    pedido_cliente = "pedido_cliente"  # palavra-chave ou pedido explícito de pessoa
    falhas_seguidas = "falhas_seguidas"  # bot falhou duas vezes seguidas
    limite_hora = "limite_hora"  # teto de respostas por hora atingido
    ia_nao_configurada = "ia_nao_configurada"  # sem IA ou chave válida
    sem_fundamento = "sem_fundamento"  # evidência insuficiente ou fora do negócio
    numero_sem_fundamento = "numero_sem_fundamento"  # número na resposta sem fonte
    ferramenta_transferir = "ferramenta_transferir"  # o modelo chamou transferir_para_humano
    atendente_assumiu = "atendente_assumiu"  # atendente respondeu pelo painel


ROTULOS_MOTIVO = {
    MotivoTransferencia.pedido_cliente: "o cliente pediu para falar com uma pessoa",
    MotivoTransferencia.falhas_seguidas: "o bot falhou duas vezes seguidas",
    MotivoTransferencia.limite_hora: "limite de respostas por hora atingido",
    MotivoTransferencia.ia_nao_configurada: "IA não configurada",
    MotivoTransferencia.sem_fundamento: "não havia informação cadastrada para responder",
    MotivoTransferencia.numero_sem_fundamento: "a resposta tinha número sem fonte confiável",
    MotivoTransferencia.ferramenta_transferir: "o bot decidiu passar para uma pessoa",
    MotivoTransferencia.atendente_assumiu: "um atendente assumiu pelo painel",
}


def rotulo_motivo(valor: str | None) -> str | None:
    """Texto do motivo para o painel; None se não há motivo ou o valor é desconhecido."""
    try:
        return ROTULOS_MOTIVO[MotivoTransferencia(valor)] if valor else None
    except ValueError:
        return None


PALAVRAS_CHAVE = frozenset({"atendente", "humano", "humana", "operador", "operadora", "gerente"})

# Pedido explícito: "falar com alguém/uma pessoa/gente de verdade", "me liga", etc.
PEDIDO_EXPLICITO = re.compile(
    r"\b(falar|conversar|atendimento)\s+com\s+(alguem|uma pessoa|pessoa|gente|um ser humano)\b"
    r"|\b(passa|passe|transfere|transfira|encaminha|encaminhe)\b.{0,15}"
    r"\bpara (alguem|uma pessoa|pessoa|um ser humano)\b"
    r"|\bpessoa de verdade\b"
    r"|\bnao (quero|gosto de) (falar com )?(robo|bot|maquina)\b"
)

# Pergunta de identidade ("você é humano?", "tô falando com um atendente?"): não é pedido de
# transferência, vai para o agente, que responde com a verdade.
_ALVO = r"(?:humano|humana|ser humano|pessoa|atendente|robo|bot|maquina|gente|ia)\b"
# Aceita saudação antes ("oi, você é humano?"), mas só no começo: pedidos reais não casam.
_SAUDACAO = r"(?:(?:oi+|ola|opa|e ai|eai|bom dia|boa tarde|boa noite)\W*)*"
PERGUNTA_IDENTIDADE = re.compile(
    rf"^\W*{_SAUDACAO}(?:(?:voce|vc|tu)\s+)?(?:e|eh|so)\s+(?:um |uma |o |a )?{_ALVO}"
    rf"|^\W*{_SAUDACAO}isso\s+(?:e|eh)\s+(?:um |uma |o |a )?{_ALVO}"
    rf"|^\W*{_SAUDACAO}(?:to|tou|estou|esta|estao)\s+falando\s+com\s+(?:um |uma |o |a )?{_ALVO}"
)

TEXTO_TRANSFERENCIA = "Só um instante, já te respondo."
TEXTO_TRANSFERENCIA_PEDIDO = "Claro! Só um instante, já te respondo."


def pediu_humano(texto: str) -> bool:
    norm = normalizar(texto)
    if PERGUNTA_IDENTIDADE.search(norm):
        return False
    palavras = set(re.findall(r"[a-z]+", norm))
    return bool(palavras & PALAVRAS_CHAVE) or bool(PEDIDO_EXPLICITO.search(norm))


def registrar_resultado(conversa: Conversa, falhou: bool) -> bool:
    """Atualiza o contador e diz se atingiu o limite de falhas seguidas."""
    conversa.falhas_seguidas = (conversa.falhas_seguidas or 0) + 1 if falhou else 0
    return conversa.falhas_seguidas >= LIMITE_FALHAS


def transferir(conversa: Conversa, motivo: MotivoTransferencia) -> None:
    conversa.status = StatusConversa.humano
    conversa.falhas_seguidas = 0
    conversa.transferida_em = datetime.now(UTC)
    conversa.transferida_motivo = motivo.value
    log.info("conversa %s: transferida motivo=%s", conversa.id, motivo.value)


def devolver_bot(conversa: Conversa) -> None:
    conversa.status = StatusConversa.bot
    conversa.falhas_seguidas = 0
    conversa.transferida_motivo = None

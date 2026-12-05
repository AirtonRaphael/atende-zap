"""Fluxo de uma mensagem recebida: idempotência, persistência e resposta."""
import logging

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.llm import LLM, LLMError
from app.models import Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Direcao, Origem
from app.schemas.mensagem import Acao, MensagemEntrada, MensagemSaida
from app.services import faq, handoff

log = logging.getLogger(__name__)

RESPOSTA_SEM_FAQ = (
    "Não encontrei essa informação por aqui. "
    "Pode reformular a pergunta ou digitar *atendente* para falar com uma pessoa."
)
RESPOSTA_ERRO_LLM = (
    "Tive um problema para responder agora. "
    "Tente de novo em instantes ou digite *atendente* para falar com uma pessoa."
)


def ja_processada(session: Session, wa_message_id: str) -> bool:
    stmt = select(Mensagem.id).where(Mensagem.wa_message_id == wa_message_id)
    return session.scalar(stmt) is not None


def obter_cliente(session: Session, telefone: str, nome: str | None) -> Cliente:
    cliente = session.scalar(select(Cliente).where(Cliente.telefone == telefone))
    if cliente is None:
        cliente = Cliente(telefone=telefone, nome=nome)
        session.add(cliente)
        session.flush()
    elif nome and not cliente.nome:
        cliente.nome = nome
    return cliente


def obter_conversa_aberta(session: Session, cliente: Cliente) -> Conversa:
    stmt = (
        select(Conversa)
        .where(Conversa.cliente_id == cliente.id, Conversa.status != StatusConversa.fechada)
        .order_by(Conversa.id.desc())
        .limit(1)
    )
    conversa = session.scalar(stmt)
    if conversa is None:
        conversa = Conversa(cliente_id=cliente.id, status=StatusConversa.bot)
        session.add(conversa)
        session.flush()
    return conversa


def gerar_resposta(session: Session, llm: LLM, texto: str) -> tuple[str, bool]:
    """Devolve (texto, falhou). `falhou` conta para a regra de transferência."""
    resultados = faq.buscar(session, texto)
    if not resultados:
        return RESPOSTA_SEM_FAQ, True  # nada no FAQ: nem chama o LLM
    try:
        resposta = llm.responder(faq.montar_prompt(texto, resultados))
    except LLMError as e:
        log.warning("falha no LLM: %s", e)
        return RESPOSTA_ERRO_LLM, True
    if faq.e_sem_resposta(resposta):
        return RESPOSTA_SEM_FAQ, True
    return resposta, False


def _responder_bot(
    session: Session, conversa: Conversa, telefone: str, texto: str, acao: Acao
) -> MensagemSaida:
    session.add(
        Mensagem(conversa_id=conversa.id, direcao=Direcao.saida, origem=Origem.bot, texto=texto)
    )
    session.commit()
    return MensagemSaida(acao=acao, telefone=telefone, conversa_id=conversa.id, texto=texto)


def processar(session: Session, llm: LLM, entrada: MensagemEntrada) -> MensagemSaida:
    if ja_processada(session, entrada.wa_message_id):
        return MensagemSaida(acao=Acao.ignorar, telefone=entrada.telefone)

    cliente = obter_cliente(session, entrada.telefone, entrada.nome)
    conversa = obter_conversa_aberta(session, cliente)
    session.add(
        Mensagem(
            conversa_id=conversa.id,
            direcao=Direcao.entrada,
            origem=Origem.cliente,
            texto=entrada.texto,
            wa_message_id=entrada.wa_message_id,
        )
    )
    conversa.atualizada_em = func.now()  # painel ordena pela última atividade
    try:
        session.flush()  # grava já: o unique de wa_message_id barra a corrida
    except IntegrityError:
        session.rollback()
        return MensagemSaida(acao=Acao.ignorar, telefone=entrada.telefone)

    if conversa.status == StatusConversa.humano:
        session.commit()
        return MensagemSaida(
            acao=Acao.aguardar_humano, telefone=entrada.telefone, conversa_id=conversa.id
        )

    if handoff.pediu_humano(entrada.texto):
        handoff.transferir(conversa)
        return _responder_bot(
            session, conversa, entrada.telefone, handoff.TEXTO_TRANSFERENCIA, Acao.transferir
        )

    resposta, falhou = gerar_resposta(session, llm, entrada.texto)
    if handoff.registrar_resultado(conversa, falhou):
        handoff.transferir(conversa)
        return _responder_bot(
            session, conversa, entrada.telefone, handoff.TEXTO_TRANSFERENCIA_FALHAS, Acao.transferir
        )
    return _responder_bot(session, conversa, entrada.telefone, resposta, Acao.responder)

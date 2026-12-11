"""Fluxo de uma mensagem recebida: idempotência, persistência e resposta."""
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integrations.calendario import CalendarClient
from app.llm import LLM, Consumo
from app.models import Cliente, Conversa, Mensagem
from app.models.conversa import StatusConversa
from app.models.mensagem import Direcao, Origem
from app.schemas.mensagem import Acao, MensagemEntrada, MensagemSaida
from app.services import agente, handoff
from app.services.agente import RESPOSTA_ERRO_LLM  # noqa: F401 (reexporta)
from app.services.clientes import obter_cliente


def ja_processada(session: Session, tenant_id: int, wa_message_id: str) -> bool:
    stmt = select(Mensagem.id).where(
        Mensagem.tenant_id == tenant_id, Mensagem.wa_message_id == wa_message_id
    )
    return session.scalar(stmt) is not None


def obter_conversa_aberta(session: Session, tenant_id: int, cliente: Cliente) -> Conversa:
    stmt = (
        select(Conversa)
        .where(
            Conversa.tenant_id == tenant_id,
            Conversa.cliente_id == cliente.id,
            Conversa.status != StatusConversa.fechada,
        )
        .order_by(Conversa.id.desc())
        .limit(1)
    )
    conversa = session.scalar(stmt)
    if conversa is None:
        conversa = Conversa(tenant_id=tenant_id, cliente_id=cliente.id, status=StatusConversa.bot)
        session.add(conversa)
        session.flush()
    return conversa


def _responder_bot(
    session: Session,
    tenant_id: int,
    conversa: Conversa,
    telefone: str,
    texto: str,
    acao: Acao,
    consumo: Consumo | None = None,
) -> MensagemSaida:
    """Grava a resposta do bot. `consumo` None = não passou pelo agente (tokens NULL)."""
    mensagem = Mensagem(
        tenant_id=tenant_id, conversa_id=conversa.id, direcao=Direcao.saida, origem=Origem.bot,
        texto=texto,
    )
    if consumo is not None:
        mensagem.tokens_entrada = consumo.entrada
        mensagem.tokens_saida = consumo.saida
        mensagem.tokens_cache = consumo.cache
    session.add(mensagem)
    session.commit()
    return MensagemSaida(acao=acao, telefone=telefone, conversa_id=conversa.id, texto=texto)


def processar(
    session: Session, tenant_id: int, llm: LLM, calendario: CalendarClient,
    entrada: MensagemEntrada,
) -> MensagemSaida:
    if ja_processada(session, tenant_id, entrada.wa_message_id):
        return MensagemSaida(acao=Acao.ignorar, telefone=entrada.telefone)

    cliente = obter_cliente(session, tenant_id, entrada.telefone, entrada.nome)
    conversa = obter_conversa_aberta(session, tenant_id, cliente)
    session.add(
        Mensagem(
            tenant_id=tenant_id,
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
    # confirma antes do agente: erro numa ferramenta desfaz só o trabalho dela
    session.commit()

    if conversa.status == StatusConversa.humano:
        return MensagemSaida(
            acao=Acao.aguardar_humano, telefone=entrada.telefone, conversa_id=conversa.id
        )

    if handoff.pediu_humano(entrada.texto):
        handoff.transferir(conversa, handoff.MotivoTransferencia.pedido_cliente)
        return _responder_bot(
            session, tenant_id, conversa, entrada.telefone, handoff.TEXTO_TRANSFERENCIA_PEDIDO,
            Acao.transferir,
        )

    r = agente.responder(
        session, tenant_id, llm, calendario, conversa, entrada.telefone, cliente.nome
    )
    # o agente leva segundos: se o atendente assumiu pelo portal nesse meio-tempo
    # (outra transação, já confirmada), a resposta do bot é descartada
    session.refresh(conversa, ["status"])
    if conversa.status == StatusConversa.humano:
        session.rollback()
        return MensagemSaida(
            acao=Acao.aguardar_humano, telefone=entrada.telefone, conversa_id=conversa.id
        )
    if r.transferir:
        handoff.transferir(conversa, r.motivo)
        return _responder_bot(
            session, tenant_id, conversa, entrada.telefone, handoff.TEXTO_TRANSFERENCIA,
            Acao.transferir, r.consumo,
        )
    if handoff.registrar_resultado(conversa, r.falhou):
        handoff.transferir(conversa, handoff.MotivoTransferencia.falhas_seguidas)
        return _responder_bot(
            session, tenant_id, conversa, entrada.telefone, handoff.TEXTO_TRANSFERENCIA,
            Acao.transferir, r.consumo,
        )
    return _responder_bot(
        session, tenant_id, conversa, entrada.telefone, r.texto, Acao.responder, r.consumo
    )

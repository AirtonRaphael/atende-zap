"""Agendamento: valida o horário, checa conflito local e no provedor, cria o evento."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.calendario import CalendarClient
from app.models import Agendamento, Cliente
from app.services.conversa import obter_cliente

STATUS_CONFIRMADO = "confirmado"


class HorarioInvalido(ValueError):
    pass


class HorarioIndisponivel(Exception):
    pass


def como_utc(dt: datetime) -> datetime:
    """Postgres devolve com fuso; SQLite devolve ingênuo (gravado em UTC)."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def conflito_local(session: Session, inicio: datetime, fim: datetime) -> bool:
    stmt = select(Agendamento.id).where(
        Agendamento.status == STATUS_CONFIRMADO,
        Agendamento.inicio < fim,
        Agendamento.fim > inicio,
    )
    return session.scalar(stmt.limit(1)) is not None


def agendar(
    session: Session,
    calendario: CalendarClient,
    telefone: str,
    inicio: datetime,
    nome: str | None = None,
    duracao_min: int | None = None,
    agora: datetime | None = None,
) -> tuple[Agendamento, Cliente]:
    if inicio.tzinfo is None:
        raise HorarioInvalido("Informe o horário com fuso (ex.: 2026-12-10T19:00:00-03:00)")
    agora = agora or datetime.now(UTC)
    inicio = inicio.astimezone(UTC)
    fim = inicio + timedelta(minutes=duracao_min or settings.agenda_duracao_min)

    if inicio <= agora:
        raise HorarioInvalido("Horário no passado")
    if inicio > agora + timedelta(days=settings.agenda_max_dias):
        raise HorarioInvalido(f"Só agendamos até {settings.agenda_max_dias} dias à frente")

    # banco primeiro: barato e pega reservas que o provedor ainda não refletiu
    if conflito_local(session, inicio, fim) or not calendario.livre(inicio, fim):
        raise HorarioIndisponivel("Horário indisponível")

    cliente = obter_cliente(session, telefone, nome)
    quem = cliente.nome or telefone
    evento_id = calendario.criar_evento(
        titulo=f"Reserva: {quem}",
        inicio=inicio,
        fim=fim,
        descricao=f"Agendado pelo WhatsApp.\nCliente: {quem}\nTelefone: {telefone}",
    )
    agendamento = Agendamento(
        cliente_id=cliente.id,
        provedor=calendario.nome,
        evento_id=evento_id,
        inicio=inicio,
        fim=fim,
        status=STATUS_CONFIRMADO,
    )
    session.add(agendamento)
    session.commit()
    return agendamento, cliente


def listar(
    session: Session, telefone: str | None = None, a_partir: datetime | None = None
) -> list[tuple[Agendamento, Cliente]]:
    stmt = (
        select(Agendamento, Cliente)
        .join(Cliente, Cliente.id == Agendamento.cliente_id)
        .order_by(Agendamento.inicio)
    )
    if telefone:
        stmt = stmt.where(Cliente.telefone == telefone)
    if a_partir:
        stmt = stmt.where(Agendamento.inicio >= a_partir.astimezone(UTC))
    return [(a, c) for a, c in session.execute(stmt)]

"""Agendamento: valida o horário, checa conflito local e no provedor, cria o evento."""
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.calendario import CalendarClient
from app.models import Agendamento, Cliente
from app.services.clientes import obter_cliente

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

    if not _no_horario_de_atendimento(inicio, fim):
        raise HorarioInvalido("Fora do horário de atendimento")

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


def _hora(valor: str) -> time:
    h, m = valor.strip().split(":")
    return time(int(h), int(m))


def _dias_abertos() -> set[int]:
    return {int(d) for d in settings.agenda_dias.split(",") if d.strip()}


def _no_horario_de_atendimento(inicio: datetime, fim: datetime) -> bool:
    """Dia aberto, dentro de [abre, fecha] e alinhado à grade que `horarios_livres` oferece."""
    fuso = ZoneInfo(settings.agenda_fuso)
    local = inicio.astimezone(fuso)
    if local.weekday() not in _dias_abertos():
        return False
    abre = datetime.combine(local.date(), _hora(settings.agenda_abre), tzinfo=fuso)
    fecha = datetime.combine(local.date(), _hora(settings.agenda_fecha), tzinfo=fuso)
    if local < abre or fim.astimezone(fuso) > fecha:
        return False
    passo = timedelta(minutes=settings.agenda_duracao_min)
    return (local - abre) % passo == timedelta(0)


def horarios_livres(
    session: Session,
    calendario: CalendarClient,
    dia: date,
    agora: datetime | None = None,
) -> list[datetime]:
    """Inícios livres do dia (no fuso da agenda), de passo `agenda_duracao_min`."""
    fuso = ZoneInfo(settings.agenda_fuso)
    agora = (agora or datetime.now(UTC)).astimezone(fuso)
    if (
        dia.weekday() not in _dias_abertos()
        or dia < agora.date()
        or dia > (agora + timedelta(days=settings.agenda_max_dias)).date()
    ):
        return []

    passo = timedelta(minutes=settings.agenda_duracao_min)
    fecha = datetime.combine(dia, _hora(settings.agenda_fecha), tzinfo=fuso)
    inicio = datetime.combine(dia, _hora(settings.agenda_abre), tzinfo=fuso)
    livres: list[datetime] = []
    while inicio + passo <= fecha:
        fim = inicio + passo
        if (
            inicio > agora
            and not conflito_local(session, inicio.astimezone(UTC), fim.astimezone(UTC))
            and calendario.livre(inicio, fim)
        ):
            livres.append(inicio)
        inicio = fim
    return livres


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

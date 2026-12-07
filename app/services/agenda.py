"""Agendamento: valida o horário, checa conflito local e no provedor, cria o evento."""
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.calendario import CalendarClient
from app.models import Agendamento, Cliente
from app.services import horario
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
    expediente = horario.obter(session)
    fim = inicio + timedelta(minutes=duracao_min or expediente.duracao_min)

    if inicio <= agora:
        raise HorarioInvalido("Horário no passado")
    if inicio > agora + timedelta(days=settings.agenda_max_dias):
        raise HorarioInvalido(f"Só agendamos até {settings.agenda_max_dias} dias à frente")

    if not _no_horario_de_atendimento(expediente, inicio, fim):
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


def _no_horario_de_atendimento(
    expediente: horario.Horario, inicio: datetime, fim: datetime
) -> bool:
    """Dia aberto, dentro de [abre, fecha] e alinhado à grade que `horarios_livres` oferece."""
    fuso = ZoneInfo(settings.agenda_fuso)
    local = inicio.astimezone(fuso)
    janela = expediente.dias.get(local.weekday())
    if janela is None:
        return False
    abre = datetime.combine(local.date(), janela[0], tzinfo=fuso)
    fecha = datetime.combine(local.date(), janela[1], tzinfo=fuso)
    if local < abre or fim.astimezone(fuso) > fecha:
        return False
    passo = timedelta(minutes=expediente.duracao_min)
    return (local - abre) % passo == timedelta(0)


def horarios_livres(
    session: Session,
    calendario: CalendarClient,
    dia: date,
    agora: datetime | None = None,
) -> list[datetime]:
    """Inícios livres do dia (no fuso da agenda), de passo igual à duração em `horario.obter`."""
    fuso = ZoneInfo(settings.agenda_fuso)
    agora = (agora or datetime.now(UTC)).astimezone(fuso)
    expediente = horario.obter(session)
    janela = expediente.dias.get(dia.weekday())
    if janela is None or _fora_da_janela_de_datas(dia, agora):
        return []

    passo = timedelta(minutes=expediente.duracao_min)
    fecha = datetime.combine(dia, janela[1], tzinfo=fuso)
    inicio = datetime.combine(dia, janela[0], tzinfo=fuso)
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


def _fora_da_janela_de_datas(dia: date, agora: datetime) -> bool:
    return dia < agora.date() or dia > (agora + timedelta(days=settings.agenda_max_dias)).date()


def motivo_sem_horarios(
    session: Session,
    calendario: CalendarClient,
    dia: date,
    agora: datetime | None = None,
    livres: list[datetime] | None = None,
) -> str | None:
    """Por que `horarios_livres` não tem nada no dia: "dia passado", "dia fechado",
    "fora do prazo", "dia encerrado" (hoje, já sem horários a oferecer), "sem vagas";
    None se há horários livres. Passe `livres` se já os tem: evita consultar o provedor de novo."""
    fuso = ZoneInfo(settings.agenda_fuso)
    agora = (agora or datetime.now(UTC)).astimezone(fuso)
    if dia < agora.date():
        return "dia passado"
    expediente = horario.obter(session)
    janela = expediente.dias.get(dia.weekday())
    if janela is None:
        return "dia fechado"
    if _fora_da_janela_de_datas(dia, agora):
        return "fora do prazo"
    if livres is None:
        livres = horarios_livres(session, calendario, dia, agora)
    if livres:
        return None
    ultimo = datetime.combine(dia, janela[1], tzinfo=fuso) - timedelta(
        minutes=expediente.duracao_min
    )
    return "dia encerrado" if dia == agora.date() and ultimo <= agora else "sem vagas"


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

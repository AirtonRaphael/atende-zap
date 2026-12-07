"""Agendamento: valida o horário, checa conflito local e no provedor, cria o evento."""
import logging
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.parametros import ParametrosAgenda, daqui_de_settings
from app.integrations.calendario import CalendarClient, CalendarError
from app.models import Agendamento, Cliente
from app.services import horario
from app.services.clientes import obter_cliente

log = logging.getLogger(__name__)

STATUS_CONFIRMADO = "confirmado"
MSG_INDISPONIVEL = "Horário indisponível"
MSG_OUTRA_DURACAO = (
    "Já existe uma reserva sua neste horário com outra duração: "
    "o serviço pedido não cabe nela."
)


class HorarioInvalido(ValueError):
    pass


class HorarioIndisponivel(Exception):
    pass


class Reserva(NamedTuple):
    agendamento: Agendamento
    cliente: Cliente
    criado: bool  # False: já existia uma reserva idêntica deste cliente (pedido repetido)


def como_utc(dt: datetime) -> datetime:
    """Postgres devolve com fuso; SQLite devolve ingênuo (gravado em UTC)."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def conflito_local(session: Session, tenant_id: int, inicio: datetime, fim: datetime) -> bool:
    stmt = select(Agendamento.id).where(
        Agendamento.tenant_id == tenant_id,
        Agendamento.status == STATUS_CONFIRMADO,
        Agendamento.inicio < fim,
        Agendamento.fim > inicio,
    )
    return session.scalar(stmt.limit(1)) is not None


def agendamento_proprio(
    session: Session, tenant_id: int, telefone: str, inicio: datetime
) -> Agendamento | None:
    """Reserva confirmada deste mesmo cliente exatamente neste início (para ser idempotente)."""
    stmt = (
        select(Agendamento)
        .join(Cliente, Cliente.id == Agendamento.cliente_id)
        .where(
            Agendamento.tenant_id == tenant_id,
            Cliente.telefone == telefone,
            Agendamento.status == STATUS_CONFIRMADO,
            Agendamento.inicio == inicio.astimezone(UTC),
        )
        .limit(1)
    )
    return session.scalars(stmt).first()


def _reserva_idempotente(
    session: Session, tenant_id: int, telefone: str, inicio: datetime, fim: datetime
) -> Reserva | None:
    """Reserva confirmada deste cliente neste início. Repetir o pedido (mesmo `fim`) devolve a
    que já existe; outra duração no mesmo início é conflito. Outro início que sobreponha a
    própria reserva não passa por aqui: é conflito comum."""
    existente = agendamento_proprio(session, tenant_id, telefone, inicio)
    if existente is None:
        return None
    if como_utc(existente.fim) != fim:
        raise HorarioIndisponivel(MSG_OUTRA_DURACAO)
    return Reserva(existente, session.get(Cliente, existente.cliente_id), False)


def agendar(
    session: Session,
    tenant_id: int,
    calendario: CalendarClient,
    telefone: str,
    inicio: datetime,
    nome: str | None = None,
    duracao_min: int | None = None,
    agora: datetime | None = None,
    servico: str | None = None,
    parametros: ParametrosAgenda | None = None,
) -> Reserva:
    """Valida, reserva no banco e só então cria o evento no provedor.

    Idempotente (única checagem do sistema, usada pela API REST e pelo bot): o mesmo cliente
    pedindo o mesmo intervalo de novo recebe a reserva existente (`criado=False`). O índice
    único parcial em `agendamentos(inicio)` barra a corrida entre chamadas simultâneas que pedem
    o MESMO início: quem perde a corrida recebe a reserva do vencedor (se for o mesmo cliente e
    intervalo) ou `HorarioIndisponivel`.

    Limite: o índice só compara inícios iguais. Duas chamadas simultâneas com inícios diferentes
    que se sobrepõem (10:00-11:00 e 10:30-11:30) podem passar juntas, porque a checagem de
    conflito é feita antes do `flush`; barrar isso exigiria uma restrição de exclusão no banco
    (só Postgres) ou serializar os agendamentos.
    """
    parametros = parametros or daqui_de_settings()
    if inicio.tzinfo is None:
        raise HorarioInvalido("Informe o horário com fuso (ex.: 2026-12-10T19:00:00-03:00)")
    agora = agora or datetime.now(UTC)
    inicio = inicio.astimezone(UTC)
    expediente = horario.obter(session, tenant_id)
    fim = inicio + timedelta(minutes=duracao_min or parametros.duracao_min)

    if inicio <= agora:
        raise HorarioInvalido("Horário no passado")
    if inicio > agora + timedelta(days=parametros.max_dias):
        raise HorarioInvalido(f"Só agendamos até {parametros.max_dias} dias à frente")

    if not _no_horario_de_atendimento(expediente, inicio, fim, parametros):
        raise HorarioInvalido("Fora do horário de atendimento")

    repetido = _reserva_idempotente(session, tenant_id, telefone, inicio, fim)
    if repetido is not None:
        return repetido

    # banco primeiro: barato e pega reservas que o provedor ainda não refletiu
    if conflito_local(session, tenant_id, inicio, fim) or not calendario.livre(inicio, fim):
        raise HorarioIndisponivel(MSG_INDISPONIVEL)

    cliente = obter_cliente(session, tenant_id, telefone, nome)
    quem = cliente.nome or telefone
    agendamento = Agendamento(
        tenant_id=tenant_id, cliente_id=cliente.id, provedor=calendario.nome, evento_id=None,
        inicio=inicio, fim=fim, status=STATUS_CONFIRMADO, servico=servico,
    )
    session.add(agendamento)
    try:
        session.flush()  # reserva o horário (índice único) antes de criar o evento
    except IntegrityError:
        session.rollback()  # perdeu a corrida para outra chamada que já gravou este início
        repetido = _reserva_idempotente(session, tenant_id, telefone, inicio, fim)
        if repetido is not None:
            return repetido
        raise HorarioIndisponivel(MSG_INDISPONIVEL) from None
    try:
        evento_id = calendario.criar_evento(
            titulo=f"Reserva: {quem}" + (f" - {servico}" if servico else ""),
            inicio=inicio,
            fim=fim,
            descricao=(
                "Agendado pelo WhatsApp.\n"
                + (f"Serviço: {servico}\n" if servico else "")
                + f"Cliente: {quem}\nTelefone: {telefone}"
            ),
        )
    except Exception:
        session.rollback()  # sem evento, sem reserva
        raise
    agendamento.evento_id = evento_id
    try:
        session.commit()
    except Exception:
        session.rollback()
        try:
            calendario.apagar_evento(evento_id)  # não deixa evento órfão
        except CalendarError:
            log.error("evento %s do provedor %s ficou órfão", evento_id, calendario.nome)
        raise
    return Reserva(agendamento, cliente, True)


def _passo(parametros: ParametrosAgenda) -> timedelta:
    return timedelta(minutes=parametros.passo_min)


def _no_horario_de_atendimento(
    expediente: horario.Horario, inicio: datetime, fim: datetime, parametros: ParametrosAgenda
) -> bool:
    """Dia aberto, dentro de [abre, fecha] e alinhado à grade que `horarios_livres` oferece."""
    fuso = ZoneInfo(parametros.fuso)
    local = inicio.astimezone(fuso)
    janela = expediente.dias.get(local.weekday())
    if janela is None:
        return False
    abre = datetime.combine(local.date(), janela[0], tzinfo=fuso)
    fecha = datetime.combine(local.date(), janela[1], tzinfo=fuso)
    if local < abre or fim.astimezone(fuso) > fecha:
        return False
    return (local - abre) % _passo(parametros) == timedelta(0)


def horarios_livres(
    session: Session,
    tenant_id: int,
    calendario: CalendarClient,
    dia: date,
    duracao_min: int | None = None,
    agora: datetime | None = None,
    parametros: ParametrosAgenda | None = None,
) -> list[datetime]:
    """Inícios livres do dia (no fuso da agenda), na grade de `agenda_passo_min` a partir da
    hora de abrir, em que o intervalo inteiro da duração cabe no expediente e está livre."""
    parametros = parametros or daqui_de_settings()
    fuso = ZoneInfo(parametros.fuso)
    agora = (agora or datetime.now(UTC)).astimezone(fuso)
    janela = horario.obter(session, tenant_id).dias.get(dia.weekday())
    if janela is None or _fora_da_janela_de_datas(dia, agora, parametros):
        return []

    duracao = timedelta(minutes=duracao_min or parametros.duracao_min)
    fecha = datetime.combine(dia, janela[1], tzinfo=fuso)
    inicio = datetime.combine(dia, janela[0], tzinfo=fuso)
    livres: list[datetime] = []
    while inicio + duracao <= fecha:
        fim = inicio + duracao
        if (
            inicio > agora
            and not conflito_local(session, tenant_id, inicio.astimezone(UTC), fim.astimezone(UTC))
            and calendario.livre(inicio, fim)
        ):
            livres.append(inicio)
        inicio += _passo(parametros)
    return livres


def _fora_da_janela_de_datas(dia: date, agora: datetime, parametros: ParametrosAgenda) -> bool:
    return dia < agora.date() or dia > (agora + timedelta(days=parametros.max_dias)).date()


def motivo_sem_horarios(
    session: Session,
    tenant_id: int,
    calendario: CalendarClient,
    dia: date,
    agora: datetime | None = None,
    livres: list[datetime] | None = None,
    duracao_min: int | None = None,
    parametros: ParametrosAgenda | None = None,
) -> str | None:
    """Por que `horarios_livres` não tem nada no dia: "dia passado", "dia fechado",
    "fora do prazo", "dia encerrado" (hoje, sem nenhum início da grade que ainda caiba a
    duração), "sem vagas"; None se há horários livres. Passe `livres` se já os tem: evita
    consultar o provedor de novo."""
    parametros = parametros or daqui_de_settings()
    fuso = ZoneInfo(parametros.fuso)
    agora = (agora or datetime.now(UTC)).astimezone(fuso)
    if dia < agora.date():
        return "dia passado"
    janela = horario.obter(session, tenant_id).dias.get(dia.weekday())
    if janela is None:
        return "dia fechado"
    if _fora_da_janela_de_datas(dia, agora, parametros):
        return "fora do prazo"
    if livres is None:
        livres = horarios_livres(session, tenant_id, calendario, dia, duracao_min, agora, parametros)
    if livres:
        return None
    if dia == agora.date():
        duracao = timedelta(minutes=duracao_min or parametros.duracao_min)
        inicio = datetime.combine(dia, janela[0], tzinfo=fuso)
        fecha = datetime.combine(dia, janela[1], tzinfo=fuso)
        while inicio + duracao <= fecha:
            if inicio > agora:
                return "sem vagas"  # ainda há início possível; estava tudo ocupado
            inicio += _passo(parametros)
        return "dia encerrado"
    return "sem vagas"


def listar(
    session: Session, tenant_id: int, telefone: str | None = None,
    a_partir: datetime | None = None,
) -> list[tuple[Agendamento, Cliente]]:
    stmt = (
        select(Agendamento, Cliente)
        .join(Cliente, Cliente.id == Agendamento.cliente_id)
        .where(Agendamento.tenant_id == tenant_id)
        .order_by(Agendamento.inicio)
    )
    if telefone:
        stmt = stmt.where(Cliente.telefone == telefone)
    if a_partir:
        stmt = stmt.where(Agendamento.inicio >= a_partir.astimezone(UTC))
    return [(a, c) for a, c in session.execute(stmt)]

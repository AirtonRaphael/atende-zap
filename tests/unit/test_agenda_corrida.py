"""Agendamento à prova de corrida: índice único parcial, idempotência única em agenda.agendar."""
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import settings
from app.integrations.calendario import CalendarError, FakeCalendar
from app.models import Agendamento, Cliente
from app.services import agenda
from app.services.agenda import HorarioIndisponivel, Reserva
from tests.unit.horarios import gravar

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)
INICIO = datetime(2026, 12, 10, 19, 0, tzinfo=FUSO)
TEL, OUTRO = "5511999990000", "5511888880000"


@pytest.fixture(autouse=True)
def horario(session, tenant, monkeypatch):
    monkeypatch.setattr(settings, "agenda_fuso", "America/Sao_Paulo")
    monkeypatch.setattr(settings, "agenda_passo_min", 60)
    gravar(session, tenant.id, abre="18:00", fecha="21:00")


def _agendar(session, tenant_id, cal, tel=TEL, inicio=INICIO, duracao=60, **kw):
    return agenda.agendar(session, tenant_id, cal, tel, inicio, nome="Ana", duracao_min=duracao,
                          agora=AGORA, **kw)


def test_retorna_reserva_criada_e_desempacota_em_tres(session, tenant, fake_cal):
    r = _agendar(session, tenant.id, fake_cal, servico="Limpeza")
    assert isinstance(r, Reserva) and r.criado is True
    ag, cliente, criado = r
    assert ag.servico == "Limpeza" and cliente.telefone == TEL and criado is True
    assert ag.evento_id == "fake-1"


def test_repetir_mesmo_cliente_mesmo_intervalo_devolve_a_existente(session, tenant, fake_cal):
    primeira = _agendar(session, tenant.id, fake_cal)
    segunda = _agendar(session, tenant.id, fake_cal)
    assert segunda.criado is False and segunda.agendamento.id == primeira.agendamento.id
    assert len(fake_cal.eventos) == 1
    assert len(session.scalars(select(Agendamento)).all()) == 1


def test_mesmo_inicio_com_duracao_diferente_e_conflito_sem_alterar(session, tenant, fake_cal):
    primeira = _agendar(session, tenant.id, fake_cal, duracao=60)
    with pytest.raises(HorarioIndisponivel, match="outra duração"):
        _agendar(session, tenant.id, fake_cal, duracao=120)
    session.refresh(primeira.agendamento)
    ag = session.scalars(select(Agendamento)).one()
    assert (ag.fim - ag.inicio).total_seconds() == 3600
    assert len(fake_cal.eventos) == 1


def test_cancelado_nao_conta_como_proprio(session, tenant, fake_cal):
    primeira = _agendar(session, tenant.id, fake_cal)
    primeira.agendamento.status = "cancelado"
    session.commit()
    fake_cal.eventos.clear()  # cancelar libera o evento no provedor
    assert agenda.agendamento_proprio(session, tenant.id, TEL, INICIO) is None
    nova = _agendar(session, tenant.id, fake_cal)
    assert nova.criado is True and nova.agendamento.id != primeira.agendamento.id


def test_indice_unico_parcial_so_para_confirmados(session, tenant, fake_cal):
    ag = _agendar(session, tenant.id, fake_cal).agendamento
    outro = Cliente(tenant_id=tenant.id, telefone=OUTRO)
    session.add(outro)
    session.flush()

    def linha(status):
        return Agendamento(tenant_id=tenant.id, cliente_id=outro.id, provedor="fake",
                           inicio=ag.inicio, fim=ag.fim, status=status)

    session.add(linha("cancelado"))
    session.commit()  # cancelado no mesmo início: permitido
    session.add(linha("confirmado"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def _simular_checagem_velha(monkeypatch):
    """A checagem prévia não vê a reserva (a outra requisição ainda não tinha commitado)."""
    real = agenda.agendamento_proprio
    chamadas = []

    def velha(*a, **k):
        chamadas.append(1)
        return None if len(chamadas) == 1 else real(*a, **k)

    monkeypatch.setattr(agenda, "agendamento_proprio", velha)
    monkeypatch.setattr(agenda, "conflito_local", lambda *a, **k: False)


def test_corrida_mesmo_cliente_devolve_a_reserva_existente_sem_evento_novo(
    session, tenant, fake_cal, monkeypatch
):
    primeira = _agendar(session, tenant.id, fake_cal)
    fake_cal.eventos.clear()  # o provedor não bloqueia: só o índice único segura
    _simular_checagem_velha(monkeypatch)
    r = _agendar(session, tenant.id, fake_cal)
    assert r.criado is False and r.agendamento.id == primeira.agendamento.id
    assert fake_cal.eventos == []
    assert len(session.scalars(select(Agendamento)).all()) == 1


def test_corrida_outro_cliente_e_conflito(session, tenant, fake_cal, monkeypatch):
    _agendar(session, tenant.id, fake_cal)
    fake_cal.eventos.clear()
    _simular_checagem_velha(monkeypatch)
    with pytest.raises(HorarioIndisponivel, match="indisponível"):
        _agendar(session, tenant.id, fake_cal, tel=OUTRO)
    assert fake_cal.eventos == []
    assert len(session.scalars(select(Agendamento)).all()) == 1


def test_corrida_mesmo_cliente_duracao_diferente_e_conflito(session, tenant, fake_cal, monkeypatch):
    _agendar(session, tenant.id, fake_cal, duracao=60)
    fake_cal.eventos.clear()
    _simular_checagem_velha(monkeypatch)
    with pytest.raises(HorarioIndisponivel, match="outra duração"):
        _agendar(session, tenant.id, fake_cal, duracao=120)
    assert fake_cal.eventos == []


def test_evento_so_e_criado_depois_da_reserva_no_banco(session, tenant, fake_cal, monkeypatch):
    vistas = []
    original = fake_cal.criar_evento

    def espia(*a, **k):
        # a linha já foi enviada ao banco (flush) quando o evento é criado
        vistas.append(session.scalar(select(Agendamento.id)))
        return original(*a, **k)

    monkeypatch.setattr(fake_cal, "criar_evento", espia)
    _agendar(session, tenant.id, fake_cal)
    assert vistas and vistas[0] is not None


def test_falha_no_commit_apaga_o_evento_e_nao_deixa_linha(session, tenant, fake_cal, monkeypatch):
    def quebra():
        raise OperationalError("COMMIT", {}, Exception("banco caiu"))

    monkeypatch.setattr(session, "commit", quebra)
    with pytest.raises(OperationalError):
        _agendar(session, tenant.id, fake_cal)
    assert fake_cal.eventos == []  # sem evento órfão
    monkeypatch.undo()
    session.rollback()
    assert session.scalars(select(Agendamento)).all() == []


def test_falha_do_provedor_nao_deixa_reserva(session, tenant):
    cal = FakeCalendar()
    original = cal.criar_evento

    def falha(*a, **k):
        raise CalendarError("fake: caiu")

    cal.criar_evento = falha
    with pytest.raises(CalendarError):
        _agendar(session, tenant.id, cal)
    cal.criar_evento = original
    assert session.scalars(select(Agendamento)).all() == []
    assert _agendar(session, tenant.id, cal).criado is True  # o horário continua livre


def test_apagar_evento_que_falha_nao_mascara_o_erro_original(session, tenant, fake_cal, monkeypatch):
    def quebra():
        raise OperationalError("COMMIT", {}, Exception("x"))

    def apagar_falha(_):
        raise CalendarError("fake: indisponível")

    monkeypatch.setattr(session, "commit", quebra)
    monkeypatch.setattr(fake_cal, "apagar_evento", apagar_falha)
    with pytest.raises(OperationalError):
        _agendar(session, tenant.id, fake_cal)


def test_migracao_0013_indice_parcial_e_coluna_e_reverte(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'g.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0012")
    eng = create_engine(url)
    assert "servico" not in {c["name"] for c in inspect(eng).get_columns("agendamentos")}

    command.upgrade(cfg, "0013")
    assert "servico" in {c["name"] for c in inspect(eng).get_columns("agendamentos")}
    indices = {i["name"]: i for i in inspect(eng).get_indexes("agendamentos")}
    assert indices["uq_agendamentos_inicio_confirmado"]["unique"]
    with eng.begin() as c:
        c.execute(text("INSERT INTO clientes (telefone) VALUES ('1')"))
        ins = ("INSERT INTO agendamentos (cliente_id, provedor, inicio, fim, status) "
               "VALUES (1, 'fake', '2026-12-10 22:00:00', '2026-12-10 23:00:00', :s)")
        c.execute(text(ins), {"s": "cancelado"})
        c.execute(text(ins), {"s": "confirmado"})
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(text(ins), {"s": "confirmado"})

    command.downgrade(cfg, "0012")
    assert "uq_agendamentos_inicio_confirmado" not in {
        i["name"] for i in inspect(eng).get_indexes("agendamentos")
    }
    assert "servico" not in {c["name"] for c in inspect(eng).get_columns("agendamentos")}
    command.upgrade(cfg, "0013")
    eng.dispose()


def test_migracao_0013_com_duplicatas_falha_listando_os_horarios(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'h.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0012")
    eng = create_engine(url)
    ins = ("INSERT INTO agendamentos (cliente_id, provedor, inicio, fim, status) "
           "VALUES (1, 'fake', :i, :f, :s)")
    with eng.begin() as c:
        c.execute(text("INSERT INTO clientes (telefone) VALUES ('1')"))
        for status in ("confirmado", "confirmado", "cancelado"):
            c.execute(text(ins), {"i": "2026-12-10 22:00:00", "f": "2026-12-10 23:00:00",
                                  "s": status})
        c.execute(text(ins), {"i": "2026-12-11 22:00:00", "f": "2026-12-11 23:00:00",
                              "s": "confirmado"})
    with pytest.raises(RuntimeError) as e:
        command.upgrade(cfg, "0013")
    msg = str(e.value)
    assert "2026-12-10 22:00:00" in msg and "2026-12-11" not in msg
    assert "Cancele" in msg
    assert "servico" not in {c["name"] for c in inspect(eng).get_columns("agendamentos")}

    with eng.begin() as c:  # o dono cancela a duplicata e roda de novo
        c.execute(text("UPDATE agendamentos SET status='cancelado' WHERE id=1"))
    command.upgrade(cfg, "0013")
    assert "servico" in {c["name"] for c in inspect(eng).get_columns("agendamentos")}
    eng.dispose()


def test_utc_helper_continua(session, tenant):
    assert agenda.como_utc(datetime(2026, 1, 1)).tzinfo is UTC


def test_agendamentos_sao_isolados_por_tenant(session, tenant, fake_cal):
    from app.models.tenant import Tenant

    outro = Tenant(slug="outro-agenda", nome="Outro negócio")
    session.add(outro)
    session.commit()
    gravar(session, outro.id, abre="18:00", fecha="21:00")
    _agendar(session, tenant.id, fake_cal, tel=TEL)
    outro_cal = FakeCalendar()
    r = agenda.agendar(
        session, outro.id, outro_cal, TEL, INICIO, nome="Bia", duracao_min=60, agora=AGORA
    )
    assert r.criado is True  # mesmo telefone e horário, outro tenant: não é a mesma reserva
    assert len(agenda.listar(session, tenant.id)) == 1
    assert len(agenda.listar(session, outro.id)) == 1

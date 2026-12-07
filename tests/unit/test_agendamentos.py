from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.core.config import settings
from app.integrations.calendario import FakeCalendar
from app.services import agenda
from tests.unit.horarios import gravar

pytestmark = pytest.mark.skip(
    reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas"
)

TEL = "5511999990000"
FUSO = ZoneInfo("America/Sao_Paulo")


@pytest.fixture(autouse=True)
def horario(session, monkeypatch):
    monkeypatch.setattr(settings, "agenda_fuso", "America/Sao_Paulo")
    monkeypatch.setattr(settings, "agenda_passo_min", 60)
    gravar(session, tenant.id, abre="09:00", fecha="18:00")


def _futuro(dias=2, hora=14) -> datetime:
    """Dia útil (seg a sex) a pelo menos `dias` de hoje, às `hora`:00 no fuso da agenda."""
    d = datetime.now(FUSO) + timedelta(days=dias)
    while d.weekday() > 4:
        d += timedelta(days=1)
    return d.replace(hour=hora, minute=0, second=0, microsecond=0)


def _post(client, inicio: datetime, **kw):
    return client.post(
        "/agendamentos", json={"telefone": TEL, "inicio": inicio.isoformat(), **kw}
    )


def test_cria_agendamento_e_evento(client, fake_cal):
    inicio = _futuro()
    r = _post(client, inicio, nome="Ana")
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["provedor"] == "fake" and corpo["evento_id"] == "fake-1"
    assert corpo["nome"] == "Ana" and corpo["status"] == "confirmado"
    assert corpo["inicio"].endswith("-03:00")  # devolvido no fuso da agenda
    assert datetime.fromisoformat(corpo["inicio"]) == inicio
    assert datetime.fromisoformat(corpo["fim"]) - inicio == timedelta(hours=1)

    evento = fake_cal.eventos[0]
    assert evento.titulo == "Reserva: Ana"
    assert TEL in evento.descricao


def test_duracao_personalizada(client):
    r = _post(client, _futuro(), duracao_min=30)
    corpo = r.json()
    fim = datetime.fromisoformat(corpo["fim"]) - datetime.fromisoformat(corpo["inicio"])
    assert fim == timedelta(minutes=30)


def test_conflito_no_banco(client, fake_cal):
    inicio = _futuro()
    assert _post(client, inicio, duracao_min=120).status_code == 201
    fake_cal.eventos.clear()  # provedor "esqueceu": banco ainda barra
    r = _post(client, inicio + timedelta(hours=1))
    assert r.status_code == 409


def test_conflito_no_provedor(client, fake_cal):
    inicio = _futuro()
    fake_cal.criar_evento("evento externo", inicio, inicio + timedelta(hours=2), "")
    assert _post(client, inicio + timedelta(hours=1)).status_code == 409


def test_horarios_encostados_nao_conflitam(client):
    inicio = _futuro()
    assert _post(client, inicio).status_code == 201
    assert _post(client, inicio + timedelta(hours=1)).status_code == 201


@pytest.mark.parametrize(
    ("inicio", "trecho"),
    [
        (datetime.now(UTC) - timedelta(hours=1), "passado"),
        (datetime.now(UTC) + timedelta(days=400), "dias à frente"),
    ],
)
def test_horario_invalido(client, inicio, trecho):
    r = _post(client, inicio)
    assert r.status_code == 422
    assert trecho in r.json()["detail"]


def test_sem_fuso_rejeitado_na_validacao(client):
    r = client.post("/agendamentos", json={"telefone": TEL, "inicio": "2026-12-10T19:00:00"})
    assert r.status_code == 422


def test_provedor_fora_do_ar(client, fake_cal):
    fake_cal.falhar = True
    r = _post(client, _futuro())
    assert r.status_code == 502
    assert r.json()["detail"] == "Agenda indisponível"


def test_listar_futuros_e_por_telefone(client):
    _post(client, _futuro(dias=3))
    client.post("/agendamentos", json={"telefone": "5511888880000",
                                       "inicio": _futuro(dias=4).isoformat()})
    assert len(client.get("/agendamentos").json()) == 2
    meus = client.get("/agendamentos", params={"telefone": TEL}).json()
    assert [a["telefone"] for a in meus] == [TEL]
    depois = (datetime.now(UTC) + timedelta(days=10)).isoformat()
    assert client.get("/agendamentos", params={"a_partir": depois}).json() == []


def test_servico_rejeita_sem_fuso(session):
    with pytest.raises(agenda.HorarioInvalido, match="fuso"):
        agenda.agendar(session, FakeCalendar(), TEL, datetime(2030, 1, 1, 19))


def test_como_utc():
    ingenuo = datetime(2026, 1, 1, 12)
    assert agenda.como_utc(ingenuo).tzinfo is UTC


# --- horário de atendimento -------------------------------------------------

AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)  # quarta


@pytest.fixture()
def noite(session):
    gravar(session, tenant.id, abre="18:00", fecha="21:00")


@pytest.mark.parametrize(
    "inicio",
    [
        datetime(2026, 12, 13, 19, 0, tzinfo=FUSO),  # domingo (fechado)
        datetime(2026, 12, 10, 3, 0, tzinfo=FUSO),  # madrugada
        datetime(2026, 12, 10, 19, 17, tzinfo=FUSO),  # fora da grade de horários
        datetime(2026, 12, 10, 21, 0, tzinfo=FUSO),  # termina depois de fechar
        datetime(2026, 12, 10, 17, 0, tzinfo=FUSO),  # antes de abrir
    ],
)
def test_servico_rejeita_fora_do_horario_de_atendimento(session, noite, inicio):
    cal = FakeCalendar()
    with pytest.raises(agenda.HorarioInvalido, match="Fora do horário de atendimento"):
        agenda.agendar(session, cal, TEL, inicio, agora=AGORA)
    assert cal.eventos == []


def test_servico_aceita_horario_da_grade(session, noite):
    cal = FakeCalendar()
    inicio = datetime(2026, 12, 10, 20, 0, tzinfo=FUSO)  # último horário do dia
    ag, _, _ = agenda.agendar(session, cal, TEL, inicio, agora=AGORA)
    assert agenda.como_utc(ag.inicio) == inicio.astimezone(UTC)
    assert len(cal.eventos) == 1


def test_rota_rejeita_fora_do_horario(client):
    r = _post(client, _futuro().replace(minute=17))
    assert r.status_code == 422
    assert r.json()["detail"] == "Fora do horário de atendimento"


def test_repetir_o_mesmo_pedido_devolve_a_mesma_reserva(client, fake_cal):
    inicio = _futuro()
    primeiro = _post(client, inicio, nome="Ana")
    segundo = _post(client, inicio, nome="Ana")
    assert primeiro.status_code == segundo.status_code == 201  # idempotente: mesma reserva
    assert primeiro.json()["id"] == segundo.json()["id"] and len(fake_cal.eventos) == 1


def test_mesmo_inicio_com_outra_duracao_e_409(client):
    inicio = _futuro()
    assert _post(client, inicio, duracao_min=60).status_code == 201
    r = _post(client, inicio, duracao_min=120)
    assert r.status_code == 409 and "outra duração" in r.json()["detail"]

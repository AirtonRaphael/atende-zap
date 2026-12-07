from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.services import horario as horario_svc
from app.services.agenda import HorarioInvalido, agendar, horarios_livres, motivo_sem_horarios
from tests.unit.horarios import gravar

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)  # quarta


@pytest.fixture(autouse=True)
def horario(session):
    gravar(session, abre="18:00", fecha="21:00")


def test_lista_slots_do_dia(session, fake_cal):
    livres = horarios_livres(session, fake_cal, date(2026, 12, 10), agora=AGORA)
    assert [h.strftime("%H:%M") for h in livres] == ["18:00", "19:00", "20:00"]
    assert livres[0].tzinfo is not None


def test_exclui_ocupado_no_provedor_e_no_banco(session, fake_cal):
    fake_cal.criar_evento(
        "x",
        datetime(2026, 12, 10, 18, tzinfo=FUSO),
        datetime(2026, 12, 10, 19, tzinfo=FUSO),
        "",
    )
    agendar(
        session, fake_cal, "5511999990000", datetime(2026, 12, 10, 20, tzinfo=FUSO), agora=AGORA
    )
    livres = horarios_livres(session, fake_cal, date(2026, 12, 10), agora=AGORA)
    assert [h.strftime("%H:%M") for h in livres] == ["19:00"]


def test_hoje_so_horarios_futuros(session, fake_cal):
    agora = datetime(2026, 12, 9, 18, 30, tzinfo=FUSO)
    livres = horarios_livres(session, fake_cal, date(2026, 12, 9), agora=agora)
    assert [h.strftime("%H:%M") for h in livres] == ["19:00", "20:00"]


@pytest.mark.parametrize("dia", [date(2026, 12, 13), date(2026, 12, 8), date(2027, 3, 1)])
def test_dia_fechado_passado_ou_longe_demais(session, fake_cal, dia):
    assert horarios_livres(session, fake_cal, dia, agora=AGORA) == []


def test_sabado_so_ate_13h_e_domingo_fechado(session, fake_cal):
    dias = {d: ("09:00", "18:00") for d in range(5)} | {5: ("09:00", "13:00"), 6: None}
    horario_svc.salvar(session, dias, 60)
    sabado = horarios_livres(session, fake_cal, date(2026, 12, 12), agora=AGORA)
    assert [h.strftime("%H:%M") for h in sabado] == ["09:00", "10:00", "11:00", "12:00"]
    assert horarios_livres(session, fake_cal, date(2026, 12, 13), agora=AGORA) == []
    with pytest.raises(HorarioInvalido, match="Fora do horário"):
        agendar(session, fake_cal, "5511999990000", datetime(2026, 12, 12, 13, tzinfo=FUSO),
                agora=AGORA)
    with pytest.raises(HorarioInvalido, match="Fora do horário"):
        agendar(session, fake_cal, "5511999990000", datetime(2026, 12, 13, 10, tzinfo=FUSO),
                agora=AGORA)
    ag, _ = agendar(session, fake_cal, "5511999990000", datetime(2026, 12, 12, 12, tzinfo=FUSO),
                    agora=AGORA)
    assert ag.status == "confirmado"


def test_duracao_vem_do_banco(session, fake_cal):
    gravar(session, abre="18:00", fecha="21:00", duracao=90)
    livres = horarios_livres(session, fake_cal, date(2026, 12, 10), agora=AGORA)
    assert [h.strftime("%H:%M") for h in livres] == ["18:00", "19:30"]
    ag, _ = agendar(session, fake_cal, "5511999990000", datetime(2026, 12, 10, 19, 30, tzinfo=FUSO),
                    agora=AGORA)
    assert (ag.fim - ag.inicio).total_seconds() == 90 * 60


def test_horario_editado_vale_na_hora(session, fake_cal):
    gravar(session, abre="10:00", fecha="12:00")
    livres = horarios_livres(session, fake_cal, date(2026, 12, 10), agora=AGORA)
    assert [h.strftime("%H:%M") for h in livres] == ["10:00", "11:00"]


@pytest.mark.parametrize(
    ("dia", "motivo"),
    [
        (date(2026, 12, 8), "dia passado"),
        (date(2026, 12, 13), "dia fechado"),
        (date(2027, 6, 1), "fora do prazo"),
        (date(2026, 12, 10), None),
    ],
)
def test_motivo_sem_horarios(session, fake_cal, dia, motivo):
    assert motivo_sem_horarios(session, fake_cal, dia, AGORA) == motivo


def test_motivo_sem_vagas(session, fake_cal):
    for h in (18, 19, 20):
        agendar(session, fake_cal, "5511999990000", datetime(2026, 12, 10, h, tzinfo=FUSO),
                agora=AGORA)
    assert motivo_sem_horarios(session, fake_cal, date(2026, 12, 10), AGORA) == "sem vagas"

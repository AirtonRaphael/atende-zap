from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.core.config import settings
from app.services.agenda import agendar, horarios_livres

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)  # quarta


@pytest.fixture(autouse=True)
def horario(monkeypatch):
    monkeypatch.setattr(settings, "agenda_abre", "18:00")
    monkeypatch.setattr(settings, "agenda_fecha", "21:00")
    monkeypatch.setattr(settings, "agenda_dias", "0,1,2,3,4,5")
    monkeypatch.setattr(settings, "agenda_duracao_min", 60)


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

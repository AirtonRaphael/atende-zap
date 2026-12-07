from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.core.parametros import ParametrosAgenda, daqui_de_settings
from app.services import agenda
from tests.unit.horarios import gravar


def test_daqui_de_settings_reflete_settings_atual():
    p = daqui_de_settings()
    assert p == ParametrosAgenda(
        fuso=settings.agenda_fuso,
        duracao_min=settings.agenda_duracao_min,
        passo_min=settings.agenda_passo_min,
        max_dias=settings.agenda_max_dias,
    )


def test_horarios_livres_usa_parametros_passados_em_vez_de_settings(session, tenant, fake_cal):
    gravar(session, tenant.id, "09:00", "11:00")
    diferente = ParametrosAgenda(
        fuso="America/Sao_Paulo", duracao_min=120, passo_min=60, max_dias=30
    )
    agora = datetime(2026, 12, 7, 10, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    dia = date(2026, 12, 8)  # terça, dentro do prazo
    livres = agenda.horarios_livres(session, tenant.id, fake_cal, dia, agora=agora, parametros=diferente)
    assert livres == [datetime(2026, 12, 8, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))]


def test_horarios_livres_sem_parametros_usa_o_padrao_de_settings(session, tenant, fake_cal, monkeypatch):
    gravar(session, tenant.id, "09:00", "18:00")
    monkeypatch.setattr(settings, "agenda_duracao_min", 30)
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    agora = datetime(2026, 12, 7, 8, 0, tzinfo=ZoneInfo(settings.agenda_fuso))
    dia = date(2026, 12, 8)
    livres = agenda.horarios_livres(session, tenant.id, fake_cal, dia, agora=agora)
    assert len(livres) == (18 - 9) * 2  # grade de 30 min, 9h-18h

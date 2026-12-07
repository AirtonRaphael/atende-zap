from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.core.config import settings
from app.services import horario as horario_svc
from app.services.agenda import (
    HorarioIndisponivel,
    HorarioInvalido,
    agendar,
    horarios_livres,
    motivo_sem_horarios,
)
from tests.unit.horarios import gravar

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)  # quarta


@pytest.fixture(autouse=True)
def horario(session, tenant, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 60)  # grade de 1 h (padrão de produção: 30)
    gravar(session, tenant.id, abre="18:00", fecha="21:00")


def test_lista_slots_do_dia(session, tenant, fake_cal):
    livres = horarios_livres(session, tenant.id, fake_cal, date(2026, 12, 10), agora=AGORA)
    assert [h.strftime("%H:%M") for h in livres] == ["18:00", "19:00", "20:00"]
    assert livres[0].tzinfo is not None


def test_exclui_ocupado_no_provedor_e_no_banco(session, tenant, fake_cal):
    fake_cal.criar_evento(
        "x",
        datetime(2026, 12, 10, 18, tzinfo=FUSO),
        datetime(2026, 12, 10, 19, tzinfo=FUSO),
        "",
    )
    agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 10, 20, tzinfo=FUSO), agora=AGORA
    )
    livres = horarios_livres(session, tenant.id, fake_cal, date(2026, 12, 10), agora=AGORA)
    assert [h.strftime("%H:%M") for h in livres] == ["19:00"]


def test_hoje_so_horarios_futuros(session, tenant, fake_cal):
    agora = datetime(2026, 12, 9, 18, 30, tzinfo=FUSO)
    livres = horarios_livres(session, tenant.id, fake_cal, date(2026, 12, 9), agora=agora)
    assert [h.strftime("%H:%M") for h in livres] == ["19:00", "20:00"]


@pytest.mark.parametrize("dia", [date(2026, 12, 13), date(2026, 12, 8), date(2027, 3, 1)])
def test_dia_fechado_passado_ou_longe_demais(session, tenant, fake_cal, dia):
    assert horarios_livres(session, tenant.id, fake_cal, dia, agora=AGORA) == []


def test_sabado_so_ate_13h_e_domingo_fechado(session, tenant, fake_cal):
    dias = {d: ("09:00", "18:00") for d in range(5)} | {5: ("09:00", "13:00"), 6: None}
    horario_svc.salvar(session, tenant.id, dias)
    sabado = horarios_livres(session, tenant.id, fake_cal, date(2026, 12, 12), agora=AGORA)
    assert [h.strftime("%H:%M") for h in sabado] == ["09:00", "10:00", "11:00", "12:00"]
    assert horarios_livres(session, tenant.id, fake_cal, date(2026, 12, 13), agora=AGORA) == []
    with pytest.raises(HorarioInvalido, match="Fora do horário"):
        agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 12, 13, tzinfo=FUSO),
                agora=AGORA)
    with pytest.raises(HorarioInvalido, match="Fora do horário"):
        agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 13, 10, tzinfo=FUSO),
                agora=AGORA)
    ag, _, _ = agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 12, 12, tzinfo=FUSO),
                    agora=AGORA)
    assert ag.status == "confirmado"


def _horas(livres):
    return [h.strftime("%H:%M") for h in livres]


def test_duracao_do_servico_define_os_inicios_que_cabem(session, tenant, fake_cal, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    dia = date(2026, 12, 10)  # quinta, 18h às 21h
    assert _horas(horarios_livres(session, tenant.id, fake_cal, dia, 30, agora=AGORA)) == [
        "18:00", "18:30", "19:00", "19:30", "20:00", "20:30"
    ]
    assert _horas(horarios_livres(session, tenant.id, fake_cal, dia, 90, agora=AGORA)) == [
        "18:00", "18:30", "19:00", "19:30"
    ]
    assert _horas(horarios_livres(session, tenant.id, fake_cal, dia, 180, agora=AGORA)) == ["18:00"]
    assert horarios_livres(session, tenant.id, fake_cal, dia, 181, agora=AGORA) == []
    # sem duração: o padrão do .env (60 min)
    assert _horas(horarios_livres(session, tenant.id, fake_cal, dia, agora=AGORA))[-1] == "20:00"


def test_agendar_com_duracao_propria(session, tenant, fake_cal, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    ag, _, _ = agendar(session, tenant.id, fake_cal, "5511999990000",
                       datetime(2026, 12, 10, 19, 30, tzinfo=FUSO),
                    duracao_min=90, agora=AGORA)
    assert (ag.fim - ag.inicio).total_seconds() == 90 * 60
    with pytest.raises(HorarioInvalido, match="Fora do horário"):  # 20:30 + 60 passa das 21h
        agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 11, 20, 30, tzinfo=FUSO),
                duracao_min=60, agora=AGORA)
    with pytest.raises(HorarioInvalido, match="Fora do horário"):  # fora da grade de 30 min
        agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 11, 19, 15, tzinfo=FUSO),
                duracao_min=30, agora=AGORA)


def test_conflito_considera_a_duracao_inteira(session, tenant, fake_cal, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 10, 19, 30, tzinfo=FUSO),
            duracao_min=30, agora=AGORA)  # ocupa 19:30-20:00
    dia = date(2026, 12, 10)
    assert "19:00" not in _horas(horarios_livres(session, tenant.id, fake_cal, dia, 60, agora=AGORA))
    assert "19:00" in _horas(horarios_livres(session, tenant.id, fake_cal, dia, 30, agora=AGORA))


def test_horario_editado_vale_na_hora(session, tenant, fake_cal):
    gravar(session, tenant.id, abre="10:00", fecha="12:00")
    livres = horarios_livres(session, tenant.id, fake_cal, date(2026, 12, 10), agora=AGORA)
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
def test_motivo_sem_horarios(session, tenant, fake_cal, dia, motivo):
    assert motivo_sem_horarios(session, tenant.id, fake_cal, dia, AGORA) == motivo


def test_motivo_sem_vagas(session, tenant, fake_cal):
    for h in (18, 19, 20):
        agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 10, h, tzinfo=FUSO),
                agora=AGORA)
    assert motivo_sem_horarios(session, tenant.id, fake_cal, date(2026, 12, 10), AGORA) == "sem vagas"


def test_motivo_depende_da_duracao(session, tenant, fake_cal, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    dia = date(2026, 12, 10)
    agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 10, 19, 30, tzinfo=FUSO),
            duracao_min=30, agora=AGORA)
    for h in (18, 20):
        agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 10, h, tzinfo=FUSO),
                duracao_min=60, agora=AGORA)
    # sobraram 19:00-19:30 (30 min) e nada mais
    assert motivo_sem_horarios(session, tenant.id, fake_cal, dia, AGORA, duracao_min=30) is None
    assert motivo_sem_horarios(session, tenant.id, fake_cal, dia, AGORA, duracao_min=120) == "sem vagas"


def test_dia_encerrado_hoje_quando_nenhum_inicio_cabe(session, tenant, fake_cal, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    hoje = date(2026, 12, 9)
    tarde = datetime(2026, 12, 9, 19, 40, tzinfo=FUSO)  # restam 20:00 (60) e 20:30 (30)
    assert motivo_sem_horarios(session, tenant.id, fake_cal, hoje, tarde, duracao_min=30) is None
    assert motivo_sem_horarios(session, tenant.id, fake_cal, hoje, tarde, duracao_min=90) == "dia encerrado"
    # outro dia nunca é "encerrado", mesmo que a duração não caiba em nenhuma grade
    assert motivo_sem_horarios(session, tenant.id, fake_cal, date(2026, 12, 10), tarde,
                               duracao_min=400) == "sem vagas"


def test_motivo_com_livres_conhecidos_nao_consulta_o_provedor(session, tenant, fake_cal):
    fake_cal.falhar = True  # qualquer chamada ao provedor levantaria
    assert motivo_sem_horarios(session, tenant.id, fake_cal, date(2026, 12, 10), AGORA, livres=[]) == (
        "sem vagas"
    )


def test_abertura_fora_do_multiplo_do_passo_alinha_pela_abertura(session, tenant, fake_cal, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    gravar(session, tenant.id, abre="09:15", fecha="11:15")
    dia = date(2026, 12, 10)
    assert _horas(horarios_livres(session, tenant.id, fake_cal, dia, 30, agora=AGORA)) == [
        "09:15", "09:45", "10:15", "10:45"
    ]
    with pytest.raises(HorarioInvalido, match="Fora do horário"):
        agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 10, 9, 30, tzinfo=FUSO),
                duracao_min=30, agora=AGORA)
    ag, _, _ = agendar(session, tenant.id, fake_cal, "5511999990000",
                       datetime(2026, 12, 10, 9, 45, tzinfo=FUSO),
                    duracao_min=30, agora=AGORA)
    assert ag.status == "confirmado"


def test_reserva_longa_colide_com_curta_e_nao_com_a_adjacente(session, tenant, fake_cal, monkeypatch):
    monkeypatch.setattr(settings, "agenda_passo_min", 30)
    agendar(session, tenant.id, fake_cal, "5511999990000", datetime(2026, 12, 10, 19, tzinfo=FUSO),
            duracao_min=60, agora=AGORA)  # 19:00-20:00
    with pytest.raises(HorarioIndisponivel):  # 18:30-20:30 invade
        agendar(session, tenant.id, fake_cal, "5511999990001", datetime(2026, 12, 10, 18, 30, tzinfo=FUSO),
                duracao_min=120, agora=AGORA)
    with pytest.raises(HorarioIndisponivel):  # 18:00-20:00 cobre
        agendar(session, tenant.id, fake_cal, "5511999990001", datetime(2026, 12, 10, 18, tzinfo=FUSO),
                duracao_min=120, agora=AGORA)
    ag, _, _ = agendar(session, tenant.id, fake_cal, "5511999990001", datetime(2026, 12, 11, 18, tzinfo=FUSO),
                    duracao_min=120, agora=AGORA)  # outro dia: ok
    assert (ag.fim - ag.inicio).total_seconds() == 7200
    # adjacente: 20:00-21:00 (60) ao lado de 19:00-20:00 não colide
    ag2, _, _ = agendar(session, tenant.id, fake_cal, "5511999990002", datetime(2026, 12, 10, 20, tzinfo=FUSO),
                     duracao_min=60, agora=AGORA)
    assert ag2.status == "confirmado"
    livres = horarios_livres(session, tenant.id, fake_cal, date(2026, 12, 10), 120, agora=AGORA)
    assert _horas(livres) == []  # 18:00-20:00 e 19:00-21:00 invadem; nada de 120 cabe

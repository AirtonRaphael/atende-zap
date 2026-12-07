import json
from datetime import time

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.models.configuracao import Configuracao
from app.services import configuracao, horario
from app.services.horario import Horario, HorarioInvalidoConfig

T = time


def _dias(**abertos):
    base = {d: None for d in range(7)}
    base.update({int(k[1:]): v for k, v in abertos.items()})
    return base


def test_linha_nova_nasce_com_valores_iniciais_do_settings(session, tenant, monkeypatch):
    monkeypatch.setattr(settings, "agenda_abre", "08:30")
    monkeypatch.setattr(settings, "agenda_fecha", "17:00")
    monkeypatch.setattr(settings, "agenda_dias", "0,2")
    cfg = configuracao.obter(session, tenant.id)
    assert not hasattr(cfg, "agenda_duracao_min")
    assert json.loads(cfg.horario_json) == {
        "0": ["08:30", "17:00"], "1": None, "2": ["08:30", "17:00"],
        "3": None, "4": None, "5": None, "6": None,
    }
    h = horario.obter(session, tenant.id)
    assert h.dias[0] == (T(8, 30), T(17, 0)) and h.dias[1] is None


def test_obter_sem_linha_cria_com_padrao(session, tenant):
    h = horario.obter(session, tenant.id)
    assert [d for d, v in h.dias.items() if v] == [0, 1, 2, 3, 4, 5]
    assert h.dias[0] == (T(9, 0), T(18, 0))


def test_obter_linha_antiga_sem_horario_usa_padrao(session, tenant):
    session.add(Configuracao(tenant_id=tenant.id, negocio_nome="X"))
    session.commit()
    session.execute(text("UPDATE configuracao SET horario_json = ''"))
    session.commit()
    assert horario.obter(session, tenant.id).dias[6] is None


def test_salvar_e_obter(session, tenant):
    horario.salvar(
        session, tenant.id,
        _dias(d0=("09:00", "18:00"), d5=("09:00", "13:00")),
    )
    session.commit()
    session.expire_all()
    h = horario.obter(session, tenant.id)
    assert h == Horario(
        dias=_dias(d0=(T(9), T(18)), d5=(T(9), T(13)))
    )


def test_salvar_aceita_time(session, tenant):
    horario.salvar(session, tenant.id, _dias(d1=(T(10), T(12))))
    assert horario.obter(session, tenant.id).dias[1] == (T(10), T(12))


@pytest.mark.parametrize(
    ("dias", "trecho"),
    [
        (_dias(d0=("18:00", "09:00")), "abrir"),
        (_dias(d0=("09:00", "09:00")), "abrir"),
        (_dias(), "ao menos um dia"),
        (_dias(d0=("9h", "18:00")), "HH:MM"),
        (_dias(d0=("09:00", "25:00")), "HH:MM"),
        (_dias(d0=("", "")), "HH:MM"),
    ],
)
def test_validacao(session, tenant, dias, trecho):
    horario.salvar(session, tenant.id, _dias(d2=("09:00", "12:00")))
    with pytest.raises(HorarioInvalidoConfig, match=trecho):
        horario.salvar(session, tenant.id, dias)
    assert horario.obter(session, tenant.id).dias[2] == (T(9), T(12))  # nada gravado


def test_descrever_agrupa_dias_consecutivos():
    h = Horario(
        dias=_dias(
            d0=(T(9), T(18)), d1=(T(9), T(18)), d2=(T(9), T(18)), d3=(T(9), T(18)),
            d4=(T(9), T(18)), d5=(T(9), T(13)),
        ),
    )
    assert horario.descrever(h) == (
        "Horário de funcionamento: segunda a sexta, das 9h às 18h; sábado, das 9h às 13h; "
        "domingo: fechado."
    )


def test_descrever_minutos_pares_e_fechados_no_meio():
    h = Horario(
        dias=_dias(d0=(T(9, 30), T(18)), d1=(T(9, 30), T(18)), d3=(T(8), T(12, 45))),
    )
    assert horario.descrever(h) == (
        "Horário de funcionamento: segunda e terça, das 9h30 às 18h; quarta: fechado; "
        "quinta, das 8h às 12h45; sexta a domingo: fechado."
    )


def test_descrever_e_estavel():
    a = Horario(dias=_dias(d0=(T(9), T(18))))
    assert horario.descrever(a) == horario.descrever(a)

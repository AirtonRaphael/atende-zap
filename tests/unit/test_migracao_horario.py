import json

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings


def _colunas(eng):
    return {c["name"] for c in inspect(eng).get_columns("configuracao")}


def test_migracao_0010_preenche_a_partir_do_env_e_reverte(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    monkeypatch.setattr(settings, "agenda_abre", "08:00")
    monkeypatch.setattr(settings, "agenda_fecha", "17:30")
    monkeypatch.setattr(settings, "agenda_dias", "0,1,2,3,4")
    monkeypatch.setattr(settings, "agenda_duracao_min", 45)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0009")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("INSERT INTO configuracao (id, negocio_nome) VALUES (1, 'Clínica')"))
    assert "horario_json" not in _colunas(eng)

    command.upgrade(cfg, "0010")
    with eng.connect() as c:
        horario_json, duracao, nome = c.execute(
            text("SELECT horario_json, agenda_duracao_min, negocio_nome FROM configuracao")
        ).one()
    assert nome == "Clínica"
    assert duracao == 45
    esperado = {str(d): ["08:00", "17:30"] for d in range(5)} | {"5": None, "6": None}
    assert json.loads(horario_json) == esperado

    command.downgrade(cfg, "0009")
    assert not {"horario_json", "agenda_duracao_min"} & _colunas(eng)
    command.upgrade(cfg, "0010")
    assert {"horario_json", "agenda_duracao_min"} <= _colunas(eng)
    eng.dispose()


def test_migracao_0011_remove_duracao_e_reverte(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0010")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("INSERT INTO configuracao (id, negocio_nome) VALUES (1, 'Clínica')"))
    command.upgrade(cfg, "0011")
    assert "agenda_duracao_min" not in _colunas(eng)
    assert "horario_json" in _colunas(eng)
    with eng.connect() as c:
        assert c.execute(text("SELECT negocio_nome FROM configuracao")).scalar() == "Clínica"
    command.downgrade(cfg, "0010")
    with eng.connect() as c:
        assert c.execute(text("SELECT agenda_duracao_min FROM configuracao")).scalar() == 60
    command.upgrade(cfg, "0011")
    assert "agenda_duracao_min" not in _colunas(eng)
    eng.dispose()


def test_migracao_0010_sem_linha_de_configuracao(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'v.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0011")
    eng = create_engine(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM configuracao")).scalar() == 0
    eng.dispose()

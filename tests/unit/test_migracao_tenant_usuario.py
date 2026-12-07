"""Migração 0015: tabelas tenants e usuarios sobem e descem."""
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import settings


def test_migracao_0015_cria_e_remove_tabelas(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0014")
    eng = create_engine(url)
    tabelas = set(inspect(eng).get_table_names())
    assert "tenants" not in tabelas
    assert "usuarios" not in tabelas

    command.upgrade(cfg, "0015")
    tabelas = set(inspect(eng).get_table_names())
    assert "tenants" in tabelas
    assert "usuarios" in tabelas

    command.downgrade(cfg, "0014")
    tabelas = set(inspect(eng).get_table_names())
    assert "tenants" not in tabelas
    assert "usuarios" not in tabelas
    eng.dispose()

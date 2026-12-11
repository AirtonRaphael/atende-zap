"""Migração 0014: coluna transferida_motivo sobe e desce."""
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import settings


def test_migracao_0014_adiciona_e_remove_coluna(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0013")
    eng = create_engine(url)
    assert "transferida_motivo" not in {
        c["name"] for c in inspect(eng).get_columns("conversas")
    }

    command.upgrade(cfg, "0014")
    assert "transferida_motivo" in {c["name"] for c in inspect(eng).get_columns("conversas")}

    command.downgrade(cfg, "0013")
    assert "transferida_motivo" not in {
        c["name"] for c in inspect(eng).get_columns("conversas")
    }
    eng.dispose()

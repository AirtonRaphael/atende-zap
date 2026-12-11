from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings


def test_migracao_0012_cria_fatos_e_servicos_e_reverte(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'f.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0011")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("INSERT INTO configuracao (id, negocio_nome) VALUES (1, 'Clínica')"))
    assert "servicos" not in inspect(eng).get_table_names()

    command.upgrade(cfg, "0012")
    colunas = {c["name"]: c for c in inspect(eng).get_columns("configuracao")}
    assert "fatos_json" in colunas and colunas["fatos_json"]["nullable"] is False
    servicos = {c["name"]: c for c in inspect(eng).get_columns("servicos")}
    assert set(servicos) == {"id", "nome", "preco", "duracao_min", "descricao", "ativo", "ordem"}
    assert servicos["preco"]["nullable"] is True and servicos["nome"]["nullable"] is False
    with eng.begin() as c:
        assert c.execute(text("SELECT fatos_json FROM configuracao")).scalar() == ""
        c.execute(text("INSERT INTO servicos (nome, duracao_min) VALUES ('Limpeza', 60)"))
        assert c.execute(text("SELECT preco, descricao, ativo, ordem FROM servicos")).one() == (
            None, "", 1, 0
        )

    command.downgrade(cfg, "0011")
    assert "servicos" not in inspect(eng).get_table_names()
    assert "fatos_json" not in {c["name"] for c in inspect(eng).get_columns("configuracao")}
    with eng.connect() as c:
        assert c.execute(text("SELECT negocio_nome FROM configuracao")).scalar() == "Clínica"

    command.upgrade(cfg, "0012")
    assert "servicos" in inspect(eng).get_table_names()
    eng.dispose()

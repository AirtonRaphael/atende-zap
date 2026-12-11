"""Migrações 0016-0019: tenant default, tenant_id nas 8 tabelas (nullable -> backfill ->
NOT NULL + constraints), sobem e descem."""
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings

TABELAS = (
    "configuracao",
    "clientes",
    "conversas",
    "mensagens",
    "agendamentos",
    "servicos",
    "conhecimento_nos",
    "aprendizados",
)


def test_migracao_0016_insere_tenant_default(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0015")
    eng = create_engine(url)
    with eng.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar() == 0

    command.upgrade(cfg, "0016")
    with eng.connect() as conn:
        linhas = conn.execute(text("SELECT slug, status FROM tenants")).all()
        assert linhas == [("default", "ativo")]

    command.downgrade(cfg, "0015")
    with eng.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar() == 0
    eng.dispose()


def test_migracao_0017_adiciona_tenant_id_nullable(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0016")
    eng = create_engine(url)
    insp = inspect(eng)
    for tabela in TABELAS:
        assert "tenant_id" not in {c["name"] for c in insp.get_columns(tabela)}

    command.upgrade(cfg, "0017")
    insp = inspect(eng)
    for tabela in TABELAS:
        colunas = {c["name"]: c for c in insp.get_columns(tabela)}
        assert "tenant_id" in colunas
        assert colunas["tenant_id"]["nullable"] is True

    command.downgrade(cfg, "0016")
    insp = inspect(eng)
    for tabela in TABELAS:
        assert "tenant_id" not in {c["name"] for c in insp.get_columns(tabela)}
    eng.dispose()


def test_migracao_0018_backfill_tenant_id(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0017")
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO clientes (telefone, nome) VALUES ('5511999999999', 'Fulano')"
        ))

    command.upgrade(cfg, "0018")
    with eng.connect() as conn:
        tenant_id = conn.execute(text("SELECT id FROM tenants WHERE slug = 'default'")).scalar()
        cliente_tenant_id = conn.execute(
            text("SELECT tenant_id FROM clientes WHERE telefone = '5511999999999'")
        ).scalar()
        assert cliente_tenant_id == tenant_id

    command.downgrade(cfg, "0017")
    with eng.connect() as conn:
        assert conn.execute(
            text("SELECT tenant_id FROM clientes WHERE telefone = '5511999999999'")
        ).scalar() is None
    eng.dispose()


def test_migracao_0019_not_null_e_constraints(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0018")
    eng = create_engine(url)
    insp = inspect(eng)
    for tabela in TABELAS:
        colunas = {c["name"]: c for c in insp.get_columns(tabela)}
        assert colunas["tenant_id"]["nullable"] is True

    command.upgrade(cfg, "0019")
    eng = create_engine(url)
    insp = inspect(eng)
    for tabela in TABELAS:
        colunas = {c["name"]: c for c in insp.get_columns(tabela)}
        assert colunas["tenant_id"]["nullable"] is False

    # clientes: unique agora é composta (tenant_id, telefone) — telefone sozinho não é mais único
    with eng.begin() as conn:
        tenant_id = conn.execute(text("SELECT id FROM tenants WHERE slug = 'default'")).scalar()
        conn.execute(text(
            "INSERT INTO tenants (slug, nome, status) VALUES ('outro', 'Outro', 'ativo')"
        ))
        outro_tenant_id = conn.execute(text("SELECT id FROM tenants WHERE slug = 'outro'")).scalar()
        conn.execute(text(
            "INSERT INTO clientes (tenant_id, telefone, nome) VALUES (:t, '5511888888888', 'X')"
        ), {"t": outro_tenant_id})
        conn.execute(text(
            "INSERT INTO clientes (tenant_id, telefone, nome) VALUES (:t, '5511888888888', 'Y')"
        ), {"t": tenant_id})
        # limpa antes do downgrade: a constraint antiga (telefone sozinho) não acomoda estas
        # duas linhas, e não é papel do downgrade decidir o que fazer com dado que só existe
        # graças à constraint nova
        conn.execute(text("DELETE FROM clientes WHERE telefone = '5511888888888'"))

    command.downgrade(cfg, "0018")
    eng = create_engine(url)
    insp = inspect(eng)
    for tabela in TABELAS:
        colunas = {c["name"]: c for c in insp.get_columns(tabela)}
        assert colunas["tenant_id"]["nullable"] is True
    eng.dispose()

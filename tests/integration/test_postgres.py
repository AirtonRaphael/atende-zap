"""Verificações que só valem em Postgres: migrações completas e índice único parcial.

Rodam quando TEST_DATABASE_URL aponta para um banco de teste descartável. O fixture apaga o
schema `public` antes de cada teste, então o banco precisa terminar em `test` (trava de segurança).
"""

import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.core.config import settings

pytestmark = pytest.mark.postgres


@pytest.fixture()
def pg(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("defina TEST_DATABASE_URL")
    if not (make_url(url).database or "").endswith("test"):
        raise RuntimeError("TEST_DATABASE_URL deve apontar para banco com nome terminado em 'test'")
    monkeypatch.setattr(settings, "database_url", url)
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    yield eng
    eng.dispose()


def test_migracoes_sobem_ate_head_e_descem_ate_base(pg):
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    tabelas = set(inspect(pg).get_table_names())
    assert {"clientes", "agendamentos", "conversas", "configuracao"} <= tabelas

    command.downgrade(cfg, "base")
    assert set(inspect(pg).get_table_names()) - {"alembic_version"} == set()


def test_indice_unico_parcial_rejeita_dois_confirmados_no_mesmo_horario(pg):
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    ins = (
        "INSERT INTO agendamentos (cliente_id, provedor, inicio, fim, status) "
        "VALUES (1, 'fake', '2026-12-10 22:00:00', '2026-12-10 23:00:00', :s)"
    )
    with pg.begin() as c:
        c.execute(text("INSERT INTO clientes (telefone) VALUES ('1')"))
        c.execute(text(ins), {"s": "cancelado"})
        c.execute(text(ins), {"s": "cancelado"})
        c.execute(text(ins), {"s": "confirmado"})

    with pytest.raises(IntegrityError), pg.begin() as c:
        c.execute(text(ins), {"s": "confirmado"})

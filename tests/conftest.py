import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_calendario, get_llm, get_llm_webhook
from app.core.config import settings
from app.db.base import Base
from app.db.session import get_session
from app.integrations.calendario import FakeCalendar
from app.main import app as fastapi_app
from tests.unit.recuperacao import FakeLLMRecuperador


def pytest_collection_modifyitems(config, items):
    """Testes `postgres` só rodam quando TEST_DATABASE_URL existe (CI ou dev com Postgres)."""
    if os.environ.get("TEST_DATABASE_URL"):
        return
    pular = pytest.mark.skip(reason="defina TEST_DATABASE_URL para rodar testes de Postgres")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(pular)


@pytest.fixture(autouse=True)
def _isolar_settings(monkeypatch):
    """Evita que o .env local do desenvolvedor vaze para os testes."""
    monkeypatch.setattr(settings, "api_token", "")
    monkeypatch.setattr(settings, "painel_url", "http://localhost:8000")
    monkeypatch.setattr(settings, "config_chave", "")
    monkeypatch.setattr(settings, "jwt_chave", "chave-de-teste")
    monkeypatch.setattr(settings, "jwt_cookie_secure", False)


@pytest.fixture()
def engine():
    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session(engine):
    with Session(engine) as s:
        yield s


@pytest.fixture()
def tenant(session):
    from app.models.tenant import Tenant

    t = Tenant(slug="teste", nome="Negócio de teste")
    session.add(t)
    session.commit()
    return t


@pytest.fixture()
def fake_llm():
    return FakeLLMRecuperador(padrao="Abrimos às 18h.")


@pytest.fixture()
def fake_cal():
    return FakeCalendar()


@pytest.fixture()
def client(engine, fake_llm, fake_cal):
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def _override():
        with factory() as s:
            yield s

    fastapi_app.dependency_overrides[get_session] = _override
    fastapi_app.dependency_overrides[get_llm] = lambda: fake_llm
    fastapi_app.dependency_overrides[get_llm_webhook] = lambda: fake_llm
    fastapi_app.dependency_overrides[get_calendario] = lambda: fake_cal
    yield TestClient(fastapi_app)
    fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def usuario_assinante(session, tenant):
    """Dono do `tenant` de teste, já com senha conhecida (ASSINANTE_SENHA) e Termos já aceitos
    (testes de painel não são sobre o fluxo de aceite — esse tem fixture própria, veja
    `usuario_assinante_sem_aceite` em test_termos.py)."""
    from datetime import datetime, timezone

    from app.models.usuario import RoleUsuario
    from app.services import usuarios

    usuario = usuarios.criar(
        session, "assinante@teste.com", ASSINANTE_SENHA, RoleUsuario.assinante,
        tenant_id=tenant.id,
    )
    usuario.aceite_termos_em = datetime.now(timezone.utc)
    session.commit()
    return usuario


ASSINANTE_SENHA = "senha-super-forte-123"


@pytest.fixture()
def client_autenticado(client, usuario_assinante):
    """Cliente de teste já logado no painel (cookies de sessão do assinante)."""
    r = client.post(
        "/login",
        content=f"email={usuario_assinante.email}&senha={ASSINANTE_SENHA}",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code in (200, 303), r.text
    return client


ADMIN_SENHA = "senha-super-forte-admin-123"


@pytest.fixture()
def usuario_admin(session):
    """Dono da plataforma, sem tenant, já com senha conhecida (ADMIN_SENHA)."""
    from app.models.usuario import RoleUsuario
    from app.services import usuarios

    usuario = usuarios.criar(
        session, "admin@teste.com", ADMIN_SENHA, RoleUsuario.admin, tenant_id=None
    )
    session.commit()
    return usuario


@pytest.fixture()
def client_admin_autenticado(client, usuario_admin):
    """Cliente de teste já logado como admin da plataforma (cookies de sessão)."""
    r = client.post(
        "/login",
        content=f"email={usuario_admin.email}&senha={ADMIN_SENHA}",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code in (200, 303), r.text
    return client

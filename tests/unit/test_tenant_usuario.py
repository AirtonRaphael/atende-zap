import pytest
from sqlalchemy.exc import IntegrityError

from app.models import RoleUsuario, StatusTenant, Tenant, Usuario


def test_tenant_default_status_trial(session):
    t = Tenant(slug="padaria-joao", nome="Padaria João")
    session.add(t)
    session.flush()
    assert t.status == StatusTenant.trial


def test_tenant_slug_e_unico(session):
    session.add(Tenant(slug="padaria-joao", nome="Padaria João"))
    session.flush()
    session.add(Tenant(slug="padaria-joao", nome="Outra"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_usuario_admin_sem_tenant(session):
    admin = Usuario(email="dono@plataforma.com", senha_hash="x", role=RoleUsuario.admin)
    session.add(admin)
    session.flush()
    assert admin.tenant_id is None


def test_usuario_assinante_exige_tenant(session):
    tenant = Tenant(slug="padaria-joao", nome="Padaria João")
    session.add(tenant)
    session.flush()
    assinante = Usuario(
        email="joao@padaria.com", senha_hash="x", role=RoleUsuario.assinante,
        tenant_id=tenant.id,
    )
    session.add(assinante)
    session.flush()
    assert assinante.tenant_id == tenant.id


def test_usuario_assinante_sem_tenant_viola_constraint(session):
    assinante = Usuario(email="joao@padaria.com", senha_hash="x", role=RoleUsuario.assinante)
    session.add(assinante)
    with pytest.raises(IntegrityError):
        session.flush()


def test_usuario_email_e_unico(session):
    session.add(Usuario(email="dono@plataforma.com", senha_hash="x", role=RoleUsuario.admin))
    session.flush()
    session.add(Usuario(email="dono@plataforma.com", senha_hash="y", role=RoleUsuario.admin))
    with pytest.raises(IntegrityError):
        session.flush()

import pytest

from app.models.tenant import StatusTenant, Tenant
from app.services import tenants


def test_obter_por_slug_encontra(session, tenant):
    assert tenants.obter_por_slug(session, tenant.slug).id == tenant.id


def test_obter_por_slug_nao_encontra(session):
    assert tenants.obter_por_slug(session, "nao-existe") is None


def test_criar_cria_tenant_em_trial(session):
    t = tenants.criar(session, nome="Barbearia do Zé", slug="barbearia-ze")
    session.commit()
    assert t.id is not None
    assert t.nome == "Barbearia do Zé"
    assert t.slug == "barbearia-ze"
    assert t.status == StatusTenant.trial


def test_criar_rejeita_slug_duplicado(session, tenant):
    with pytest.raises(tenants.TenantInvalido):
        tenants.criar(session, nome="Outro nome", slug=tenant.slug)


def test_listar_retorna_todos(session, tenant):
    tenants.criar(session, nome="Segundo", slug="segundo")
    session.commit()
    resultado = tenants.listar(session)
    assert len(resultado) == 2
    assert {t.slug for t in resultado} == {tenant.slug, "segundo"}


def test_mudar_status_atualiza(session, tenant):
    atualizado = tenants.mudar_status(session, tenant.id, StatusTenant.ativo)
    session.commit()
    assert atualizado.status == StatusTenant.ativo
    assert session.get(Tenant, tenant.id).status == StatusTenant.ativo


def test_mudar_status_tenant_inexistente(session):
    with pytest.raises(tenants.TenantInvalido):
        tenants.mudar_status(session, 999999, StatusTenant.ativo)

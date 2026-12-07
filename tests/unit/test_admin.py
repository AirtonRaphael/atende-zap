from app.models.tenant import StatusTenant, Tenant
from app.models.usuario import Usuario


def test_admin_acessa_dashboard(client_admin_autenticado):
    r = client_admin_autenticado.get("/admin")
    assert r.status_code == 200


def test_assinante_nao_acessa_admin(client_autenticado):
    r = client_autenticado.get("/admin")
    assert r.status_code == 403


def test_nao_autenticado_nao_acessa_admin(client):
    r = client.get("/admin", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_lista_tenants(client_admin_autenticado, tenant):
    r = client_admin_autenticado.get("/admin/tenants")
    assert r.status_code == 200
    assert tenant.slug in r.text


def test_criar_tenant_cria_tenant_e_usuario(client_admin_autenticado, session):
    r = client_admin_autenticado.post(
        "/admin/tenants",
        data={
            "nome": "Salão da Maria",
            "slug": "salao-da-maria",
            "email": "maria@salao.com",
            "senha": "senha-forte-da-maria-123",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    novo = session.query(Tenant).filter_by(slug="salao-da-maria").one()
    assert novo.status == StatusTenant.trial
    usuario = session.query(Usuario).filter_by(email="maria@salao.com").one()
    assert usuario.tenant_id == novo.id
    assert usuario.senha_hash != "senha-forte-da-maria-123"


def test_criar_tenant_slug_duplicado_mostra_erro(client_admin_autenticado, tenant):
    r = client_admin_autenticado.post(
        "/admin/tenants",
        data={
            "nome": "Outro",
            "slug": tenant.slug,
            "email": "outro@teste.com",
            "senha": "senha-forte-123456",
        },
    )
    assert r.status_code == 200
    assert "já existe" in r.text.lower() or "slug" in r.text.lower()


def test_detalhe_tenant(client_admin_autenticado, tenant, usuario_assinante):
    r = client_admin_autenticado.get(f"/admin/tenants/{tenant.id}")
    assert r.status_code == 200
    assert usuario_assinante.email in r.text


def test_mudar_status_e_suspende_assinante(client_admin_autenticado, tenant, session):
    r = client_admin_autenticado.post(
        f"/admin/tenants/{tenant.id}/status", data={"status": "suspenso"}, follow_redirects=False
    )
    assert r.status_code == 303
    session.refresh(tenant)
    assert tenant.status == StatusTenant.suspenso


def test_assinante_suspenso_nao_acessa_painel(client_autenticado, tenant, session):
    tenant.status = StatusTenant.suspenso
    session.commit()

    r = client_autenticado.get("/painel")
    assert r.status_code == 403

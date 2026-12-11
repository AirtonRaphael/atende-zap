"""Gate de aceite dos Termos de Uso: assinante sem aceite não acessa /painel."""
import pytest

from app.models.usuario import RoleUsuario
from app.services import usuarios
from tests.conftest import ASSINANTE_SENHA


@pytest.fixture()
def usuario_sem_aceite(session, tenant):
    """Assinante recém-provisionado pelo admin: ainda não aceitou os Termos."""
    usuario = usuarios.criar(
        session, "novo@teste.com", ASSINANTE_SENHA, RoleUsuario.assinante, tenant_id=tenant.id,
    )
    session.commit()
    return usuario


@pytest.fixture()
def client_sem_aceite(client, usuario_sem_aceite):
    r = client.post(
        "/login",
        content=f"email={usuario_sem_aceite.email}&senha={ASSINANTE_SENHA}",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code in (200, 303), r.text
    return client


def test_termos_publico_sem_login_mostra_texto_sem_checkbox(client):
    r = client.get("/termos")
    assert r.status_code == 200
    assert "Termos de Uso" in r.text
    assert 'name="aceite"' not in r.text


def test_painel_sem_aceite_redireciona_para_termos(client_sem_aceite):
    r = client_sem_aceite.get("/painel", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/termos?next=/painel")


def test_termos_logado_sem_aceite_mostra_checkbox(client_sem_aceite):
    r = client_sem_aceite.get("/termos")
    assert r.status_code == 200
    assert 'name="aceite"' in r.text


def test_aceitar_sem_marcar_checkbox_mantem_bloqueio(client_sem_aceite):
    r = client_sem_aceite.post("/termos", data={"next": "/painel"})
    assert r.status_code == 400
    assert "Marque a caixa" in r.text

    r = client_sem_aceite.get("/painel", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/termos")


def test_aceitar_termos_libera_painel(client_sem_aceite):
    r = client_sem_aceite.post(
        "/termos", data={"aceite": "on", "next": "/painel"}, follow_redirects=False
    )
    assert r.status_code == 303 and r.headers["location"] == "/painel"

    r = client_sem_aceite.get("/painel", follow_redirects=False)
    assert r.status_code == 200


def test_aceite_nao_e_pedido_de_novo(client_sem_aceite):
    client_sem_aceite.post("/termos", data={"aceite": "on", "next": "/painel"})
    r = client_sem_aceite.get("/termos")
    assert "Você já aceitou" in r.text

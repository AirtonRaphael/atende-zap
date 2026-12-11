import pytest

from app.core.config import settings

ROTAS = [("get", "/conversas/teste"), ("get", "/agendamentos/teste")]


@pytest.fixture()
def com_token(monkeypatch):
    monkeypatch.setattr(settings, "api_token", "chave-n8n")


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
def test_sem_token_configurado_api_aberta(client, tenant, metodo, rota):
    assert getattr(client, metodo)(rota).status_code == 200


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
def test_com_token_exige_header(client, tenant, com_token, metodo, rota):
    assert getattr(client, metodo)(rota).status_code == 401
    assert getattr(client, metodo)(rota, headers={"X-API-Key": "errada"}).status_code == 401
    assert getattr(client, metodo)(rota, headers={"X-API-Key": "chave-n8n"}).status_code == 200


def test_mensagens_protegida(client, tenant, com_token):
    corpo = {"telefone": "5511999990000", "texto": "oi", "wa_message_id": "w1"}
    assert client.post("/mensagens/teste", json=corpo).status_code == 401
    r = client.post("/mensagens/teste", json=corpo, headers={"X-API-Key": "chave-n8n"})
    assert r.status_code == 200


def test_health_e_painel_nao_usam_api_key(client, com_token):
    assert client.get("/health").status_code == 200
    r = client.get("/painel", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")  # pede login (JWT), não X-API-Key

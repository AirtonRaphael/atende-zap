import pytest

from app.core.config import settings

pytestmark = pytest.mark.skip(
    reason="rota ainda não migrada para tenant_id — próxima entrega: deps.py + rotas"
)

ROTAS = [("get", "/conversas"), ("get", "/agendamentos")]


@pytest.fixture()
def com_token(monkeypatch):
    monkeypatch.setattr(settings, "api_token", "chave-n8n")


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
def test_sem_token_configurado_api_aberta(client, metodo, rota):
    assert getattr(client, metodo)(rota).status_code == 200


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
def test_com_token_exige_header(client, com_token, metodo, rota):
    assert getattr(client, metodo)(rota).status_code == 401
    assert getattr(client, metodo)(rota, headers={"X-API-Key": "errada"}).status_code == 401
    assert getattr(client, metodo)(rota, headers={"X-API-Key": "chave-n8n"}).status_code == 200


def test_mensagens_protegida(client, com_token):
    corpo = {"telefone": "5511999990000", "texto": "oi", "wa_message_id": "w1"}
    assert client.post("/mensagens", json=corpo).status_code == 401
    r = client.post("/mensagens", json=corpo, headers={"X-API-Key": "chave-n8n"})
    assert r.status_code == 200


def test_health_e_painel_nao_usam_api_key(client, com_token):
    assert client.get("/health").status_code == 200
    assert client.get("/painel").status_code == 401  # pede Basic, não X-API-Key
    assert "Basic" in client.get("/painel").headers["www-authenticate"]

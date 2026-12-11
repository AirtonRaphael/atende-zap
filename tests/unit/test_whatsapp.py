import hashlib
import hmac
import json

import httpx
import pytest
from cryptography.fernet import Fernet

from app.api.deps import get_whatsapp_http
from app.core.config import settings
from app.integrations.whatsapp import assinatura_valida
from app.main import app as fastapi_app
from app.models.tenant import StatusTenant
from app.services.configuracao import Alteracao, atualizar, obter


@pytest.fixture(autouse=True)
def chave(monkeypatch):
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "api_token", "tok")


@pytest.fixture(autouse=True)
def _api_key(client):
    client.headers["X-API-Key"] = "tok"


def _assinar(corpo: bytes, segredo: str = "s") -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def _meta(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    fastapi_app.dependency_overrides[get_whatsapp_http] = lambda: http


def test_assinatura_valida_e_invalida():
    corpo = '{"a": "ção"}'.encode()
    assert assinatura_valida(corpo, _assinar(corpo), "s")
    assert not assinatura_valida(corpo, _assinar(corpo, "outro"), "s")
    assert not assinatura_valida(corpo, None, "s")
    assert not assinatura_valida(corpo, _assinar(corpo, ""), "")


def test_verificar_sem_configuracao(client, tenant):
    r = client.post("/whatsapp/webhook/teste/verificar", json={"modo": "subscribe", "token": "x"})
    assert r.status_code == 200 and r.json() == {"valido": False}


def test_verificar_token_certo(client, session, tenant):
    t = obter(session, tenant.id).whatsapp_verify_token
    url = "/whatsapp/webhook/teste/verificar"
    assert client.post(url, json={"modo": "subscribe", "token": t}).json() == {"valido": True}
    assert client.post(url, json={"modo": "x", "token": t}).json() == {"valido": False}
    assert client.post(url, json={"modo": "subscribe", "token": "errado"}).json() == {
        "valido": False
    }


def test_validar_assinatura_bytes_exatos(client, session, tenant):
    atualizar(session, tenant.id, Alteracao(whatsapp_app_secret="s"))
    session.commit()
    corpo = '{"entry":  [ {"x": "ação"} ]}'.encode()
    r = client.post(
        "/whatsapp/webhook/teste/validar",
        content=corpo,
        headers={"X-Hub-Signature-256": _assinar(corpo)},
    )
    assert r.json()["valida"] is True
    assert r.json()["body"] == {"entry": [{"x": "ação"}]}
    reserial = json.dumps(json.loads(corpo)).encode()
    r = client.post(
        "/whatsapp/webhook/teste/validar",
        content=corpo,
        headers={"X-Hub-Signature-256": _assinar(reserial)},
    )
    assert r.json()["valida"] is False and r.json()["body"] is None


def test_validar_devolve_atendente_e_painel(client, session, tenant, monkeypatch):
    monkeypatch.setattr(settings, "painel_url", "http://painel")
    atualizar(session, tenant.id, Alteracao(atendente_telefone="5511999990000", whatsapp_app_secret="s"))
    session.commit()
    r = client.post("/whatsapp/webhook/teste/validar", content=b"{}")
    j = r.json()
    assert j["valida"] is False
    assert j["atendente_telefone"] == "5511999990000"
    assert j["painel_url"] == "http://painel"


def test_validar_segredo_ilegivel_nao_quebra(client, session, tenant, monkeypatch):
    atualizar(session, tenant.id, Alteracao(whatsapp_app_secret="s"))
    session.commit()
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    corpo = b"{}"
    r = client.post(
        "/whatsapp/webhook/teste/validar", content=corpo,
        headers={"X-Hub-Signature-256": _assinar(corpo)},
    )
    assert r.status_code == 200 and r.json()["valida"] is False


def test_enviar_monta_chamada_da_meta(client, session, tenant):
    atualizar(
        session, tenant.id,
        Alteracao(whatsapp_phone_number_id="123", whatsapp_token="EAA1"),
    )
    session.commit()
    vistos = []

    def handler(req: httpx.Request) -> httpx.Response:
        vistos.append(req)
        return httpx.Response(200, json={"messages": [{"id": "wamid.X"}]})

    _meta(handler)
    r = client.post("/whatsapp/teste/enviar", json={"telefone": "5511999990000", "texto": "oi"})
    assert r.status_code == 200 and r.json() == {"wamid": "wamid.X"}
    req = vistos[0]
    assert req.method == "POST" and req.url.path == "/v23.0/123/messages"
    assert req.headers["Authorization"] == "Bearer EAA1"
    assert json.loads(req.content) == {
        "messaging_product": "whatsapp",
        "to": "5511999990000",
        "type": "text",
        "text": {"body": "oi"},
    }


def test_enviar_token_vencido(client, session, tenant):
    atualizar(session, tenant.id, Alteracao(whatsapp_phone_number_id="123", whatsapp_token="EAA1"))
    session.commit()
    _meta(lambda req: httpx.Response(401, json={"error": {"code": 190, "message": "x"}}))
    r = client.post("/whatsapp/teste/enviar", json={"telefone": "5511999990000", "texto": "oi"})
    assert r.status_code == 502
    assert r.json() == {"erro": "Token da Meta inválido ou vencido"}


def test_enviar_codigo_desconhecido(client, session, tenant):
    atualizar(session, tenant.id, Alteracao(whatsapp_phone_number_id="123", whatsapp_token="EAA1"))
    session.commit()
    _meta(lambda req: httpx.Response(400, json={"error": {"code": 999}}))
    r = client.post("/whatsapp/teste/enviar", json={"telefone": "5511999990000", "texto": "oi"})
    assert r.status_code == 502 and r.json() == {"erro": "Erro da Meta (999)"}


def test_enviar_sem_configuracao(client, tenant):
    r = client.post("/whatsapp/teste/enviar", json={"telefone": "5511999990000", "texto": "oi"})
    assert r.status_code == 502 and r.json() == {"erro": "WhatsApp não configurado"}


def test_enviar_segredo_ilegivel_tem_mensagem_propria(client, session, tenant, monkeypatch):
    atualizar(session, tenant.id, Alteracao(whatsapp_phone_number_id="123", whatsapp_token="EAA1"))
    session.commit()
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    r = client.post("/whatsapp/teste/enviar", json={"telefone": "5511999990000", "texto": "oi"})
    assert r.status_code == 502
    assert r.json() == {"erro": "Token ilegível: cole o token de novo em Configurações"}


def test_enviar_sem_config_chave_com_token_guardado(client, session, tenant, monkeypatch):
    atualizar(session, tenant.id, Alteracao(whatsapp_phone_number_id="123", whatsapp_token="EAA1"))
    session.commit()
    monkeypatch.setattr(settings, "config_chave", "")
    r = client.post("/whatsapp/teste/enviar", json={"telefone": "5511999990000", "texto": "oi"})
    assert r.status_code == 502 and "ilegível" in r.json()["erro"]


def test_enviar_valida_telefone(client, tenant):
    r = client.post("/whatsapp/teste/enviar", json={"telefone": "abc", "texto": "oi"})
    assert r.status_code == 422


def test_rotas_exigem_api_key(client, tenant):
    client.headers.pop("X-API-Key")
    for url in ("verificar", "validar"):
        assert client.post(f"/whatsapp/webhook/teste/{url}", json={}).status_code == 401
    assert client.post("/whatsapp/teste/enviar", json={}).status_code == 401


def test_rotas_com_api_token_vazio_dao_503(client, tenant, monkeypatch):
    monkeypatch.setattr(settings, "api_token", "")
    for url in (
        "/whatsapp/webhook/teste/verificar", "/whatsapp/webhook/teste/validar",
        "/whatsapp/teste/enviar",
    ):
        r = client.post(url, json={"telefone": "5511999990000", "texto": "oi"})
        assert r.status_code == 503, url
        assert r.json() == {"detail": "Defina API_TOKEN no .env para usar as rotas do WhatsApp"}


def test_verificar_token_vazio_nunca_valido(client, session, tenant):
    cfg = obter(session, tenant.id)
    cfg.whatsapp_verify_token = ""
    session.commit()
    r = client.post("/whatsapp/webhook/teste/verificar", json={"modo": "subscribe", "token": ""})
    assert r.json() == {"valido": False}


def test_webhook_verificar_tenant_suspenso_devolve_invalido_sem_erro(client, session, tenant):
    tenant.status = StatusTenant.suspenso
    session.commit()
    t = obter(session, tenant.id).whatsapp_verify_token
    r = client.post(
        "/whatsapp/webhook/teste/verificar", json={"modo": "subscribe", "token": t}
    )
    assert r.status_code == 200 and r.json() == {"valido": False}


def test_cliente_interno_e_fechado_apos_cada_chamada(monkeypatch):
    from app.integrations import whatsapp as wa

    criados = []
    real = httpx.Client

    def fabrica(*a, **kw):
        resp = httpx.Response(200, json={"display_phone_number": "+1 555 0000"})
        c = real(*a, transport=httpx.MockTransport(lambda r: resp), **kw)
        criados.append(c)
        return c

    monkeypatch.setattr(wa.httpx, "Client", fabrica)
    wa.WhatsAppClient("t", "1").consultar_numero()
    assert len(criados) == 1 and criados[0].is_closed

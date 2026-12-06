import httpx
import pytest
from cryptography.fernet import Fernet

from app.api.deps import get_whatsapp_http
from app.core.config import settings
from app.main import app as fastapi_app
from app.services.configuracao import Alteracao, atualizar, obter, token

AUTH = ("admin", "segredo-teste")
URL = "/painel/configuracoes"


@pytest.fixture(autouse=True)
def preparo(monkeypatch):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())


def _meta(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    fastapi_app.dependency_overrides[get_whatsapp_http] = lambda: http


def _configurar(session):
    atualizar(
        session,
        Alteracao(
            whatsapp_token="EAAsegredo123",
            whatsapp_phone_number_id="111",
            whatsapp_waba_id="222",
        ),
    )


@pytest.mark.parametrize(
    ("metodo", "rota"),
    [
        ("get", URL),
        ("post", URL),
        ("post", URL + "/testar"),
        ("post", URL + "/ativar"),
    ],
)
def test_pagina_exige_login(client, metodo, rota):
    assert getattr(client, metodo)(rota).status_code == 401


def test_pagina_mostra_mascara_e_nao_o_segredo(client, session):
    _configurar(session)
    atualizar(session, Alteracao(whatsapp_app_secret="appsecretXYZ9"))
    html = client.get(URL, auth=AUTH).text
    assert "…o123" in html and "…XYZ9" in html
    assert "EAAsegredo123" not in html and "appsecretXYZ9" not in html
    assert 'type="password"' in html and 'autocomplete="off"' in html


def test_pagina_sem_segredo_diz_nao_configurado(client):
    assert "não configurado" in client.get(URL, auth=AUTH).text


def test_msg_da_query_nao_e_ecoada(client):
    html = client.get(URL, params={"msg": "<script>alert(1)</script>"}, auth=AUTH).text
    assert "<script>alert(1)" not in html and "alert(1)" not in html
    assert "Configurações salvas" in client.get(URL, params={"msg": "salvo"}, auth=AUTH).text


def test_salvar_formulario(client, session):
    _configurar(session)
    r = client.post(
        URL,
        data={
            "negocio_nome": "Loja Boa",
            "whatsapp_phone_number_id": " 999 ",
            "whatsapp_token": "",
            "whatsapp_app_secret": "",
        },
        auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == URL + "?msg=salvo"
    session.expire_all()
    cfg = obter(session)
    assert cfg.negocio_nome == "Loja Boa"
    assert cfg.whatsapp_phone_number_id == "999"
    assert token(cfg) == "EAAsegredo123"


def test_salvar_sem_config_chave_mostra_aviso_e_nao_grava(client, session, monkeypatch):
    atualizar(session, Alteracao(negocio_nome="Antigo"))
    monkeypatch.setattr(settings, "config_chave", "")
    r = client.post(
        URL, data={"negocio_nome": "Novo", "whatsapp_token": "EAAx"}, auth=AUTH
    )
    assert r.status_code == 200 and "CONFIG_CHAVE" in r.text
    session.expire_all()
    assert obter(session).negocio_nome == "Antigo"


def test_pagina_sem_config_chave_com_segredo_guardado(client, session, monkeypatch):
    _configurar(session)
    monkeypatch.setattr(settings, "config_chave", "")
    r = client.get(URL, auth=AUTH)
    assert r.status_code == 200 and "ilegível" in r.text


def test_chave_trocada_nao_quebra_pagina(client, session, monkeypatch):
    _configurar(session)
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    r = client.get(URL, auth=AUTH)
    assert r.status_code == 200 and "ilegível" in r.text


def test_testar_conexao_ok(client, session):
    _configurar(session)
    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(
            200, json={"display_phone_number": "+55 19 99999-0000", "verified_name": "Loja"}
        )

    _meta(handler)
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200
    assert "Conectado: Loja (+55 19 99999-0000)" in r.text
    assert vistos[0].url.path == "/v23.0/111"
    assert "EAAsegredo123" not in r.text


def test_testar_conexao_erro_da_meta(client, session):
    _configurar(session)
    _meta(lambda req: httpx.Response(401, json={"error": {"code": 190}}))
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200 and "Token da Meta inválido ou vencido" in r.text


def test_testar_sem_configuracao(client):
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200 and "WhatsApp não configurado" in r.text


def test_ativar_recebimento(client, session):
    _configurar(session)
    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(200, json={"success": True})

    _meta(handler)
    r = client.post(URL + "/ativar", auth=AUTH)
    assert "Recebimento ativado" in r.text
    assert vistos[0].method == "POST"
    assert vistos[0].url.path == "/v23.0/222/subscribed_apps"


def test_ativar_sem_waba_id(client, session):
    atualizar(session, Alteracao(whatsapp_token="EAA1", whatsapp_phone_number_id="111"))
    r = client.post(URL + "/ativar", auth=AUTH)
    assert r.status_code == 200 and "WABA" in r.text


def test_ativar_erro_da_meta(client, session):
    _configurar(session)
    _meta(lambda req: httpx.Response(400, json={"error": {"code": 100}}))
    r = client.post(URL + "/ativar", auth=AUTH)
    assert "ID do número ou da conta inválido" in r.text


def test_bloco_meta_tem_url_e_verify_token(client, session, monkeypatch):
    monkeypatch.setattr(settings, "n8n_webhook_url", "https://n8n.exemplo.com/")
    verify = obter(session).whatsapp_verify_token
    html = client.get(URL, auth=AUTH).text
    assert "https://n8n.exemplo.com/webhook/whatsapp" in html
    assert verify in html
    assert html.count("Copiar") >= 2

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


def test_testar_com_id_da_conta_no_lugar_do_numero(client, session):
    _configurar(session)
    # a Meta aceita o ID da WABA, mas devolve campos de conta, não de número
    _meta(lambda req: httpx.Response(200, json={"id": "111", "name": "Conta", "timezone_id": "1"}))
    r = client.post(URL + "/testar", auth=AUTH)
    assert r.status_code == 200
    assert "Conectado" not in r.text
    assert "não é de um número de telefone" in r.text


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


# ---- CSRF: Origin/Referer de outro site ----

def test_post_com_origin_de_outro_site_da_403(client, session):
    _configurar(session)
    r = client.post(
        URL, data={"negocio_nome": "Hack"}, auth=AUTH, headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403
    session.expire_all()
    assert obter(session).negocio_nome != "Hack"
    for rota in (URL + "/testar", URL + "/ativar", "/painel/conversas/1/devolver-bot"):
        r = client.post(rota, auth=AUTH, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403, rota


def test_post_com_referer_de_outro_site_da_403(client):
    r = client.post(URL, data={}, auth=AUTH, headers={"Referer": "https://evil.example/x"})
    assert r.status_code == 403


def test_post_com_origin_null_da_403(client):
    assert client.post(URL, data={}, auth=AUTH, headers={"Origin": "null"}).status_code == 403


def test_post_com_origin_do_proprio_painel_passa(client):
    for origem in ("http://testserver", "http://localhost:8000"):
        r = client.post(
            URL,
            data={"negocio_nome": "Loja"},
            auth=AUTH,
            headers={"Origin": origem},
            follow_redirects=False,
        )
        assert r.status_code == 303, origem


def test_get_com_origin_de_fora_nao_e_barrado(client):
    r = client.get(URL, auth=AUTH, headers={"Origin": "https://evil.example"})
    assert r.status_code == 200


# ---- validação dos campos ----

def test_token_colado_no_campo_de_id_e_rejeitado(client, session):
    atualizar(session, Alteracao(negocio_nome="Antigo", whatsapp_phone_number_id="111"))
    r = client.post(
        URL,
        data={"negocio_nome": "Novo", "whatsapp_phone_number_id": "EAAG" + "x" * 150},
        auth=AUTH,
    )
    assert r.status_code == 200 and 'role="alert"' in r.text
    assert 'value="Novo"' in r.text  # valor digitado (não secreto) preservado
    session.expire_all()
    cfg = obter(session)
    assert cfg.negocio_nome == "Antigo" and cfg.whatsapp_phone_number_id == "111"


@pytest.mark.parametrize(
    "campos",
    [
        {"negocio_nome": "   "},
        {"negocio_nome": "x" * 121},
        {"atendente_telefone": "123"},
        {"atendente_telefone": "+55 (11) 9999"},
        {"atendente_telefone": "1" * 16},
        {"whatsapp_waba_id": "abc"},
        {"whatsapp_phone_number_id": "1" * 41},
    ],
)
def test_campos_invalidos_nao_gravam(client, session, campos):
    atualizar(session, Alteracao(negocio_nome="Antigo"))
    r = client.post(URL, data=campos, auth=AUTH)
    assert r.status_code == 200 and 'role="alert"' in r.text
    session.expire_all()
    cfg = obter(session)
    assert cfg.negocio_nome == "Antigo" and not cfg.atendente_telefone and not cfg.whatsapp_waba_id


def test_campos_vazios_ou_validos_passam(client, session):
    r = client.post(
        URL,
        data={
            "negocio_nome": "Loja",
            "atendente_telefone": "5511988880000",
            "whatsapp_phone_number_id": "",
            "whatsapp_waba_id": "123",
        },
        auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_inputs_tem_maxlength(client):
    html = client.get(URL, auth=AUTH).text
    assert html.count("maxlength=") >= 4


# ---- avisos ----

def test_aviso_quando_api_token_vazio(client):
    assert "API_TOKEN" in client.get(URL, auth=AUTH).text


def test_sem_aviso_com_api_token(client, monkeypatch):
    monkeypatch.setattr(settings, "api_token", "t")
    assert "Defina API_TOKEN" not in client.get(URL, auth=AUTH).text


def test_segredo_ilegivel_mostra_banner(client, session, monkeypatch):
    _configurar(session)
    monkeypatch.setattr(settings, "config_chave", Fernet.generate_key().decode())
    r = client.get(URL, auth=AUTH)
    assert "Token/segredo ilegível: a CONFIG_CHAVE mudou ou está vazia. Cole-os de novo." in r.text


def test_sem_segredo_nao_mostra_banner_de_ilegivel(client):
    assert "Token/segredo ilegível" not in client.get(URL, auth=AUTH).text
